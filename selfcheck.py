"""핵심 자체 점검(이슈 #1051, 결정 1049.8) — 트래커 DB, 상태 저장소 백업 신선도, TLS 인증서 만료.

점검은 관제소 자신을 재므로 핵심 tick(`tick.main`)의 한 자리로 돈다. 예전에는 home 플러그인의 감시
tick(`watch.gather` 의 다섯째·여섯째)에 있어서 home 을 끈 설치에는 백업도 점검도 없었다.

- 트래커 DB(이슈 #1837): 새로 열어 읽히는지와 잠금·WAL 세대를 잰다(`dbguard.check`). DB 파일이 없으면 점검이 꺼진다.
- 백업: `state_backup.BACKUP_DIR`(site.toml `[backup] dir`)이 비면 백업도 이 점검도 꺼진다.
- TLS: `config.TLS_CERT` 파일이 없으면 점검이 꺼진다(루프백 평문 설치에는 인증서가 없다).
- 보관 측정(이슈 #2325): 보관 정책 대장의 측정 기록(`config.RETENTION_LOG_PATH`)이 이틀 넘게 안 남았으면 실패다.
  기록이 한 줄도 없는데 측정 배치 잡이 꺼졌거나 아직 한 번도 안 돌았으면 점검이 서지 않는다(대장은 측정 기록
  자리를 늘 가지므로 비는 일이 없다).
- 느려짐(이슈 #20671): 하루 한 번 저녁에 그날 새로 연 화면의 첫 바이트를 설정 `speed.alert_s` 와 견준다(`speed_round` — 점검 줄에는 없다).
- 게이트 시간(이슈 #20816): 하루 한 번 저녁에 저장소마다 지난 7일 머지 게이트의 가운데값을 설정 `gate.alert_min` 과 견준다(`gate_round` — 점검
  줄에는 없다). 시험이 조금씩 늘어 앞서 줄인 것이 말없이 묻히던 것을 알린다.
- 콘솔 파이썬(이슈 #20670): site `[console] serve_python` 을 적은 설치에서만 선다. 되돌아갔거나 GIL 이 다시 켜졌으면 실패다.
- 비밀값 규칙(이슈 #20765): 이슈에 오는 글을 훑는 규칙이 안 읽히면 실패다. DB 파일이 없으면 막을 글도 없어 서지 않는다.
- 사본 PC(이슈 #20676): 설정 `copy.pc` 를 고른 설치에서만 선다. 늦었으면(`copystate` 의 문턱) 실패다.

상태(전이 판정)와 결과는 home 의 `state.json`·`snapshot.json` 과 따로 둔다(`config.SELFCHECK_STATE_PATH`,
`config.SELFCHECK_SNAPSHOT_PATH`). home 감시 tick 이 자기 상태 파일을 통째로 load→save 하므로 한 파일을 둘이
쓰면 서로의 전이를 덮는다. 화면의 점검 줄은 home 현황 제공자(`infra_view.snapshot`)가 이 결과를 자기 점검
뒤에 이어 붙여 낸다(`checks` — 낡은 결과는 실패 줄로 바꿔서). 알림은 전이 때만, 핵심 알림 경로(`notify.emit_detail`)로 home 인프라 알림과 같은
모양(제목·우선순위·태그, 단추 없음)으로 간다."""
import datetime
import json
import math
import os
import statistics
import subprocess
import sys
import time

import config
import copystate
import dbguard
import navlog
import notify
import scope
import servepy
import state
import state_backup
import tlsserve
import tracker
import wdhome

# 상태 저장소 백업(이슈 #531)의 신호. 백업이 조용히 죽는 걸 막는 유일한 장치라, 유닛 이름은 여기 한 벌만
# 둔다(`systemd/backup-state.{service,timer}.in` 템플릿의 유닛 이름과 같아야 한다 — 어긋나면 `systemctl show` 가 rc=0 에
# `LoadState=not-found` 를 내고, 그 함정은 `unit_status` 가 None 으로 접어 "못 읽었다" 로 운다).
# 이름 있는 벌(이슈 #20204)은 벌 접미가 붙는다(`config.unit_name`).
BACKUP_SERVICE_UNIT = config.unit_name("backup-state.service")   # 실행 1회 — 실패하면 여기 남는다
BACKUP_TIMER_UNIT = config.unit_name("backup-state.timer")       # 꺼지면 그 뒤로 한 번도 안 돈다
# 스냅샷 실물의 나이 임계. 타이머가 **매일 04:00** 이라(그 유닛의 `OnCalendar`) 48시간이면 *한 밤을 통째로
# 거른 것*까지는 봐준다 — 재부팅·정전으로 한 회차가 빠지는 일은 실재하고, 그때마다 울면 그 경보는 곧 아무도
# 안 보는 배경음이 된다. 날카로운 그물은 A(실행 실패)·B(타이머 미가동) 쪽이고 **이 축은 둘이 다 놓친 경우를
# 늦게라도 잡는 최후의 그물**이라, 좁히는 것보다 넉넉한 쪽이 제 역할에 맞다.
BACKUP_MAX_AGE_SEC = 48 * 3600
TLS_WARN_DAYS = 30   # 만료 이만큼 전부터 tls_cert 점검이 부른다(인증서 경로는 `config.TLS_CERT`)
# 보관 측정 기록의 나이 임계. 측정은 매일 05:10 한 번이라 48시간이면 한 밤을 통째로 거른 것까지는 봐준다(백업 축과
# 같은 판단). 화면 머리의 낡음 칩도 이 값을 쓴다(`retention.MEASURE_STALE_SEC`).
RETENTION_MAX_AGE_SEC = 48 * 3600
# 기록이 한 줄도 없을 때, 측정 잡이 마지막으로 자식을 띄운 뒤 이만큼 지나도 기록이 없으면 실패다. 측정 예산이 30분이라
# 6시간이면 넉넉하다. 잡이 한 번도 안 돌았으면(갓 배포한 설치) 울지 않는다 — 첫 05:10 을 기다리는 중이다.
RETENTION_FIRST_GRACE_SEC = 6 * 3600

# 느려짐 점검(이슈 #20671) — 견주는 값은 설정이고 아래 둘은 안전 막이라 상수다. 이동이 적은 날의 가운데 값은 한두 번에 흔들린다.
OPS_LOG = os.environ.get("OPS_SVC_LOG", wdhome.path("ops.log"))   # `console.OPS_LOG` 와 같은 값
SPEED_MIN_MOVES = 100
SPEED_HOUR = 18          # 이 시각 뒤 첫 tick 이 그날을 한 번 본다 — 낮의 이동이 거의 다 쌓였고 아직 사람이 있는 때다

# 알림 모양 — home `recovery.note` 와 같은 표(우선순위·태그만 쓰고 단추는 없다).
_PRIO = {"urgent": 5, "high": 4, "info": 3}
_TAG = {"urgent": "rotating_light", "high": "warning", "info": "information_source"}


# ── 수집 ──────────────────────────────────────────────────────────────────

# `systemctl --user show` 가 내주는 것 중 **토큰 값만** 읽는다. `ActiveState`·`Result`·`ExecMainStatus` 는
# 어느 로케일에서나 같은 문자열이고, `LoadState` 는 유닛이 존재하기는 하는지를 가르는 유일한 표시다.
#
# **타임스탬프 계열은 일부러 안 읽는다.** `ExecMainExitTimestamp` 는 로케일로 찍힌 문장이라("Sun 2026-09-13
# 08:24:10 KST" — 2026-09-13 실측) 파싱이 로케일·타임존에 매인다. 신선도는 스냅샷 실물의 나이로 잰다
# (`state_backup.latest`) — 유닛이 성공을 보고해도 목적지가 빌 수 있으니, 그쪽이 끝단까지 잰 정직한 값이다.
_UNIT_PROPS = ("ActiveState", "Result", "ExecMainStatus", "LoadState")


def unit_status(unit):
    """`systemctl --user show <unit>` → {'active_state','result','exit_status'} 또는 None(못 읽음).

    **못 읽은 것을 반쪽 dict 로 내지 않는다.** 부분값을 주면 점검이 그 반쪽으로 판정하는데, 이 수집기가
    지키는 것이 하필 "조용히 죽은 백업"이라 반쪽 판정은 곧 가짜 초록이다.

    **없는 유닛도 None 이다.** `systemctl show` 는 유닛이 없어도 rc=0 에 `Result=success` 를 낸다(2026-09-13
    실측) — 그대로 믿으면 유닛을 지우거나 이름이 어긋난 순간 "마지막 실행 성공"이 된다. `LoadState=not-found`
    가 그걸 가르는 유일한 표시라 함께 물어보고 여기서 접는다.

    타이머에는 `ExecMainStatus` 가 아예 없다(띄우는 프로세스가 없다) — `exit_status` 는 None 이 되지만
    **dict 는 낸다.** 없다고 None 으로 접으면 멀쩡히 떠 있는 타이머가 매번 '못 읽었다'로 빨개진다."""
    argv = ["systemctl", "--user", "show", unit]
    argv += [f"--property={p}" for p in _UNIT_PROPS]
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=10)
    except (subprocess.TimeoutExpired, OSError):
        return None
    if proc.returncode != 0:
        return None
    vals = {}
    for line in (proc.stdout or "").splitlines():
        k, sep, v = line.partition("=")
        if sep:
            vals[k.strip()] = v.strip()
    # 출력 순서는 요청순도 알파벳순도 아니다(실측) — 키로 가른다.
    #
    # **`masked` 는 여기서 접지 않는다.** masked 유닛도 `ActiveState=inactive` 를 정직하게 낸다 — 즉 "타이머가
    # 안 떠 있다" 로 제대로 읽힌다. None 으로 접으면 그 사실이 "상태를 못 읽었다" 라는 틀린 말로 바뀐다.
    load = vals.get("LoadState")
    if not load or load == "not-found" or "ActiveState" not in vals:
        return None
    try:
        exit_status = int(vals["ExecMainStatus"])
    except (KeyError, ValueError):
        exit_status = None
    return {"active_state": vals.get("ActiveState"),
            "result": vals.get("Result"),
            "exit_status": exit_status}


# ── 판정(순수) ────────────────────────────────────────────────────────────

def _result(name, ok, severity, detail):
    return {"name": name, "ok": ok, "severity": severity, "detail": detail}


def _age_text(sec):
    """사람이 읽는 경과 길이. 한 시간 미만에서만 분을 쓴다 — 폰 알림 한 줄에 "2880분" 이 뜨면 그게
    이틀인지 사람이 암산해야 한다."""
    sec = max(int(sec), 0)
    return f"{sec // 60}분" if sec < 3600 else f"{sec // 3600}시간"


def check_backup_state(service, timer, latest, now, max_age_sec, run_word=""):
    """상태 저장소 백업(이슈 #531)이 살아 있나 — 입력 셋, 실패 모드 셋.

    `service`/`timer` 는 `unit_status` 결과 또는 None(못 읽음), `latest` 는 `state_backup.latest()` 결과 또는
    None(0장). `run_word` 는 실패한 회차가 스냅샷은 남겼는지 한 마디다(`state_backup.run_word`).

    **왜 이 점검이 있나**(2026-09-13 실측): #531 의 백업은 퇴화하면 stderr 에 찍고 정리를 건너뛴 뒤 1 로
    죽는데, **그 신호를 읽는 것이 아무 데도 없었다.** journal 은 사람이 찾아가야 보이는 자리라 조용한 백업
    실패는 몇 달을 산다 — 그동안 '백업이 있다'고 믿고 있는 것이 진짜 위험이다.

    **왜 셋을 다 보나 — 서로 갈리기 때문이다.**
      A `service` 실패 — 돌긴 돌았는데 실패했다(= 퇴화로 1 을 낸 밤).
      B `timer` 미가동 — disable·mask·stop. 그 뒤로는 **한 번도 안 돈다.**
        `OnFailure=` 유닛으로는 절대 못 잡는다(안 돈 실행에는 실패가 없다).
      C 스냅샷 없음/낡음 — A·B 가 초록을 보고해도 목적지가 빌 수 있다. 유닛 속성이 아니라 **결과물**을
        재는 유일한 축이라 끝단까지 정직하다.

    **모든 실패를 함께 낸다** — 먼저 걸린 것에서 return 하면 "타이머가 꺼졌다" 가 "마지막 실행이 실패했다"
    뒤에 숨고, 사람은 실행만 고친 뒤 꺼진 타이머를 그대로 둔다.

    **못 읽은 것은 정상이 아니다** — 미측정을 초록으로 발행하면 `state.transition` 이 직전의 진짜 실패를
    '✅ 복구' 로까지 쏜다.

    복구 동작은 없다. 백업 실패를 기계가 자동으로 되돌릴 길이 없고, 되돌리는 척하는
    버튼이 오히려 사람을 안 오게 만든다."""
    parts = []
    # A. 마지막 실행. `Result` 와 `ActiveState` 는 **따로 뒤집힌다** — 시그널로 죽은 회차는
    # ActiveState=failed 인데 Result 가 success 로 남을 수 있다.
    if service is None:
        parts.append("마지막 실행 상태를 못 읽었다")
    elif service.get("result") != "success" or service.get("active_state") == "failed":
        bits = [f"result={service.get('result')}",
                f"ActiveState={service.get('active_state')}"]
        if service.get("exit_status") is not None:
            bits.append(f"종료코드 {service['exit_status']}")
        parts.append("마지막 실행 실패(" + " · ".join(bits) + ")" + (f" — {run_word}" if run_word else ""))
    # B. 타이머. `active` 가 아닌 것은 전부 "안 떠 있다" 다 — 어느 길로 꺼졌든 결과는 같다.
    if timer is None:
        parts.append("타이머 상태를 못 읽었다")
    elif timer.get("active_state") != "active":
        parts.append(f"타이머가 안 떠 있다(ActiveState={timer.get('active_state')})")
    # C. 실물. 임계를 넉넉히 두는 것은 이 축이 **최후의 그물**이라서다.
    if not latest:
        parts.append("스냅샷이 한 장도 없다")
    else:
        age = now - (latest.get("at") or 0)
        if age > max_age_sec:
            parts.append(f"최신 스냅샷이 {_age_text(age)} 전이다"
                         f"(임계 {_age_text(max_age_sec)})")
    if parts:
        return _result("backup_state", False, "high", "백업 " + " / ".join(parts))
    return _result("backup_state", True, "high",
                   f"백업 정상 — 최신 스냅샷 {_age_text(now - latest['at'])} 전")


def check_tls_cert(not_after, now, warn_sec):
    """관제소·미리보기·ttyd 가 함께 싣는 TLS 인증서(이슈 #732)의 남은 수명.

    mkcert leaf 는 약 27개월짜리이고 갱신 자동화가 없다 — 만료 날 폰 앱·데스크톱 앱·CLI 가 한꺼번에
    끊긴다. 못 읽음·만료는 urgent, `warn_sec` 안이면 high. **못 읽은 것은 정상이 아니다.** 복구 동작은
    없다 — 갱신은 손으로 한다(docs/deploy.md 「인증서」)."""
    fix = " — 갱신: docs/deploy.md 「인증서」"
    if not_after is None:
        return _result("tls_cert", False, "urgent", "TLS 인증서 만료일을 못 읽었다" + fix)
    left = not_after - now
    if left <= 0:
        return _result("tls_cert", False, "urgent", "TLS 인증서가 만료됐다" + fix)
    days = int(left // 86400)
    # 「만료까지 N일」 이다(#760 G6-14) — 「만료 N일 전」 은 콘솔 전역의 「N일 전」(과거)과 같은 꼴이라
    # 멀쩡한 인증서가 820일 전에 만료된 것으로 읽혔다.
    if left < warn_sec:
        return _result("tls_cert", False, "high", f"TLS 인증서 만료까지 {days}일" + fix)
    return _result("tls_cert", True, "high", f"TLS 인증서 정상(만료까지 {days}일)")


def check_retention_measure(last_ts, job_enabled, now, max_age_sec, job_last_at=None):
    """보관 정책 대장(이슈 #2325)의 측정이 살아 있나 — 결과 또는 None(점검이 서지 않음).

    `last_ts` 는 기록의 마지막 성공 회차 시각(epoch) 또는 None(한 줄도 없음), `job_enabled` 는 측정 배치 잡이 켜져
    있나, `job_last_at` 은 그 잡이 마지막으로 돈 시각(epoch|None)이다. 기록도 없고 잡도 안 켜졌으면 재기 시작한 적이
    없는 설치라 점검을 세우지 않는다 — 그 자리에서 울면 대장을 안 쓰는 설치가 늘 빨갛다. 잡이 켜졌는데 기록이 없으면,
    잡이 돈 지 `RETENTION_FIRST_GRACE_SEC` 가 지났을 때만 실패다(측정 자식이 매번 죽는다). 잡이 아직 한 번도 안
    돌았으면 첫 회차를 기다리는 중이라 서지 않는다 — 배포 당일에 울지 않게.

    전이 알림은 자리마다의 상한 초과·정리 잡 이상을 측정 회차 끝에서 낸다(`retention.apply_alerts`). 그 알림은
    측정이 돌아야 나가므로, 측정이 멎은 것은 이 5분 tick 점검이 따로 잡는다."""
    if last_ts is None:
        if not job_enabled or job_last_at is None or now - job_last_at <= RETENTION_FIRST_GRACE_SEC:
            return None
        return _result("retention_measure", False, "high",
                       "보관 측정 기록이 한 줄도 없다 — 측정 배치 잡은 켜져 있다(배치 화면의 마지막 결과를 봐라)")
    age = now - last_ts
    if age > max_age_sec:
        return _result("retention_measure", False, "high",
                       f"보관 측정이 멎었다 — 마지막 측정 {_age_text(age)} 전(임계 {_age_text(max_age_sec)})")
    return _result("retention_measure", True, "high", f"보관 측정 정상 — 마지막 측정 {_age_text(age)} 전")


def _retention_measure(now):
    """`check_retention_measure` 의 입력을 모은다. 대장 모듈은 함수 안에서 싣는다(retention 이 이 모듈의
    `unit_status` 를 쓴다 — 머리에서 서로 부르면 순환이다). 입력을 못 모은 것은 실패 줄이다."""
    try:
        import retention
        got = retention.selfcheck_inputs()
    except Exception as e:  # noqa: BLE001 — 못 읽은 것은 정상이 아니다
        return _result("retention_measure", False, "high", f"보관 측정 점검을 못 했다: {e}")
    last_ts, job_enabled, job_last_at = got
    return check_retention_measure(last_ts, job_enabled, now, RETENTION_MAX_AGE_SEC, job_last_at)


# ── 한 회차 ───────────────────────────────────────────────────────────────

def check_tracker_db(problems):
    """트래커 DB 가 성한가(이슈 #1837) — `dbguard.check` 의 문제 목록으로 가른다. 깨지면 관제소 전체가 서므로 urgent 다."""
    return _result("tracker_db", not problems, "urgent", " / ".join(problems) or "관제소 DB 읽기와 잠금 정상")


def check_serve_python(want, hold, st, now):
    """콘솔이 site `[console] serve_python` 의 파이썬으로 도는가(이슈 #20670) — 결과 또는 None(키를 비웠거나 아직 다시 안 떴다).

    실패는 셋이다. 되돌아갔다(표식이 있다), GIL 없는 파이썬인데 GIL 이 다시 켜졌다, 뜨다가 멈췄다. 화면은 셋 다 나오므로
    high 다. 되돌아간 표식이 아직 안 굳었으면(지금 파이썬이 같은 코드로 떠 봐야 안다, `servepy` 머리말) 기다린다."""
    if not want:
        return None
    say = {"fail": "콘솔이 정한 파이썬으로 못 돌고 있다", "ok": "콘솔이 정한 파이썬으로 다시 돈다"}

    def out(ok, detail):
        return dict(_result("serve_python", ok, "high", detail), say=say)
    if hold is not None:
        if hold.get("confirmed") is False and now - (hold.get("at") or 0) <= 2 * servepy.BOOT_LIMIT_S:
            return None
        return out(False, f"콘솔이 지금 파이썬으로 되돌아가 있다: {hold.get('why') or '사람이 표식을 두었다'} — "
                          f"까닭을 보고 {wdhome.shown('serve-python.hold')} 를 지운 뒤 콘솔을 다시 띄운다")
    if st.get("phase") == "trying" and now - (st.get("at") or 0) > 2 * servepy.BOOT_LIMIT_S:
        return out(False, "콘솔이 정한 파이썬으로 뜨다가 멈췄다 — 콘솔 로그의 [serve-python] 줄을 본다")
    if st.get("phase") != "up" or st.get("python") != want:
        return None
    if st.get("gil"):
        return out(False, f"파이썬 {st.get('version')} 의 GIL 이 다시 켜졌다 — 이 파이썬을 모르는 C 모듈이 실렸다")
    return out(True, f"콘솔이 파이썬 {st.get('version')}{'(GIL 없음)' if st.get('gil') is False else ''} 로 돈다")


def _serve_python(now):
    try:
        return check_serve_python(config.SERVE_PYTHON, servepy.read_hold(), servepy.read_state(), now)
    except Exception as e:  # noqa: BLE001 — 못 읽은 것은 정상이 아니다
        return _result("serve_python", False, "high", f"콘솔 파이썬 점검을 못 했다: {e}")


def check_console_copy(st, now):
    """사본 PC(이슈 #20676) — `st` 는 `copystate.status`. 늦었을 때만 실패이고, 진 걸음이 있으면 까닭을 함께 적는다.
    알림은 PC 화면으로 잇는다(`path`)."""
    at = f"마지막 사본 {_age_text(now - st['ok_at'])} 전" if st["ok_at"] is not None else "다 보낸 사본이 아직 없다"
    if st["late"]:
        # 폰 알림은 본문 앞쪽만 보인다 — 긴 까닭보다 진 걸음의 이름을 먼저 적는다
        lost = ", ".join(x["name"] for x in st["steps"] if not x["ok"])
        why = (f" · 진 걸음: {lost}" if lost else "") + (f" · {st['error']}" if st["error"] else "")
        res = _result("console_copy", False, "high", f"{st['pc']} · {at}{why}")
    else:
        word = "첫 사본을 기다리는 중이다" if st["ok_at"] is None else at
        res = _result("console_copy", True, "high", f"{st['pc']} 사본 정상 — {word}")
    res["path"] = "/infra/pc"
    res["say"] = {"fail": f"{st['pc']} 의 사본이 늦다", "ok": f"{st['pc']} 의 사본이 다시 놓인다"}
    return res


def _secret_rules():
    """비밀값 문(이슈 #20765)의 규칙이 읽히나. 안 읽히면 콘솔은 글을 훑지 않고 저장하니 사람이 고쳐야 한다. 문과 같은 규칙을 이 프로세스에서 한 번 읽어 본다."""
    try:
        import secretgate       # 함수 안 — 콘솔 쪽 모듈을 여럿 싣는다
        why = secretgate.rules_problem()
    except Exception as e:  # noqa: BLE001 — 못 잰 것은 정상이 아니다
        why = f"비밀값 규칙 점검을 못 했다: {type(e).__name__}"
    res = _result("secret_rules", not why, "high",
                  f"{why}. 이슈에 오는 글을 검사 없이 저장하고 있다. 관제소의 secret-scrub 폴더와 이 PC 의 비밀값 파일을 본다" if why else "비밀값 규칙이 읽힌다")
    res["say"] = {"fail": "비밀값 검사가 멈췄다", "ok": "비밀값 검사가 다시 돈다"}
    return res


def _console_copy(now):
    """설정 `copy.pc` 가 비었으면 None."""
    if not os.path.isfile(tracker.DB_PATH):
        return None
    try:
        import defaults
        conn = tracker.connect()
        try:
            pc = defaults.get(conn, "copy.pc")
        finally:
            conn.close()
        if not pc:
            return None
        copystate.chosen(pc, now)
        return check_console_copy(copystate.status(pc, now), now)
    except Exception as e:  # noqa: BLE001 — 못 읽은 것은 정상이 아니다
        return _result("console_copy", False, "high", f"사본 점검을 못 했다: {e}")


def _backup_run_word(svc):
    """실패한 백업 회차가 스냅샷은 남겼나(이슈 #20872). 실패가 아니거나 못 물으면 빈 글 — 덧붙이는 말이라 점검을 죽이지 않는다."""
    if not svc or (svc.get("result") == "success" and svc.get("active_state") != "failed"):
        return ""
    import timers  # 함수 안에서 싣는다 — 실패한 때만 쓴다
    try:
        return state_backup.run_word(timers.start_at("backup-state"))
    except Exception:  # noqa: BLE001
        return ""


def gather(now):
    """켜진 점검의 결과 목록 — 트래커 DB 와 비밀값 규칙(DB 파일이 있을 때) 다음 백업 다음 TLS(화면 줄 순서가 옮기기 전과 같다), 그 뒤 보관 측정과 콘솔 파이썬."""
    out = []
    if os.path.isfile(tracker.DB_PATH):
        out.append(check_tracker_db(dbguard.check(tracker.DB_PATH)))
        out.append(_secret_rules())
    if state_backup.BACKUP_DIR:
        svc = unit_status(BACKUP_SERVICE_UNIT)
        out.append(check_backup_state(
            svc, unit_status(BACKUP_TIMER_UNIT),
            state_backup.latest(), now=now, max_age_sec=BACKUP_MAX_AGE_SEC, run_word=_backup_run_word(svc)))
    if os.path.isfile(config.TLS_CERT):
        out.append(check_tls_cert(tlsserve.cert_not_after(config.TLS_CERT), now=now,
                                  warn_sec=TLS_WARN_DAYS * 86400))
    rm = _retention_measure(now)
    if rm:
        out.append(rm)
    sp = _serve_python(now)
    if sp:
        out.append(sp)
    cc = _console_copy(now)
    if cc:
        out.append(cc)
    return out


def _publish(event, res, url=None, slot="", actions=(), once="", suppress="", refs=None):
    """알림 한 장. `once` 는 다시 보내도 알림함에 한 행만 남길 열쇠다(`notify.emit_detail` 의 `dedup`·`same_row`). `suppress` 는 알림함에만 적는 까닭,
    `refs` 는 거두기가 읽을 근거다.
    보냈거나 게이트에 걸렸으면 True, 발송이 실패했으면 False — 다시 해 볼지는 부른 쪽이 정한다."""
    say = res.get("say")                # 있으면 제목이 말이다(PC 알림 — 이슈 #20228). 없으면 점검 이름 꼴
    if event == "to_ok":
        kind, title, prio, tags = "watch_ok", f"✅ {say['ok']}" if say else f"✅ 복구: {res['name']}", 3, ["white_check_mark"]
    else:
        kind, title = "watch_fail", f"🔴 {say['fail']}" if say else f"🔴 {res['name']}"
        prio, tags = _PRIO[res["severity"]], [_TAG[res["severity"]]]
    # 꼴 하나 — home 인프라 알림(`watch.py`, 칸 없이 자동 손질)과 같은 점검의 같은 알림이 폰에서 같은 제목·본문으로 나온다
    # (`tests/test_selfcheck_shape.py`). 그래서 `about`·`gist` 는 빈 값(=손질이 제목·본문에서 짓는다)으로 둔다.
    sent, gate = notify.emit_detail(kind, title, body=res["detail"],
                                    url=url or f"{config.OPS_SVC_BASE}/infra/check",     # 기본은 점검 탭(이슈 #20163)
                                    prio=prio, tags=tags, actions=list(actions),
                                    about="", gist="", **({"slot": slot} if slot else {}),
                                    **({"dedup": once, "same_row": True} if once else {}),
                                    **({"suppress": suppress} if suppress else {}), **({"refs": refs} if refs else {}))
    if not sent and not gate:
        # 상태 파일은 이미 새 상태로 넘어가므로, 여기서 조용히 지나가면 다음 회차에도 "같은 상태 반복"으로
        # 무발행이 되어 장애가 통째로 묻힌다 — 놓친 사실만은 남긴다.
        print(f"[watch] 알림 발송 실패 — {event} {res['name']}: {res['detail']}", file=sys.stderr)
    elif gate:
        print(f"[watch] {event} {res['name']} 게이트({gate})로 미발송", file=sys.stderr)
    return bool(sent or gate)


# ── PC 점검(이슈 #20228 판 2) ─────────────────────────────────────────────

PC_PREFIXES = ("pc_up:", "pc_setup:", "pc_busy:", "pc_mem:", "pc_disk:")


def _busy_result(r, sample):
    """과부하 결과 하나. 쓸 수 있는 메모리가 모자란지는 `mem` 에 따로 싣는다(`pc_mem:<이름>`) — 따로 이어 보고 따로 거둔다. 글은 시안 4.6절이고
    (이슈 #20886) 못 잰 값은 말하지 않는다. 글의 이름은 한눈 알림과 같아 관제소 PC 는 `box_name()` 이다."""
    import pcs
    name = r["name"]
    if r.get("ssh") == "local":
        import statusbar
        name = statusbar.box_name()
    load, left = (pcs._num(sample.get(k)) for k in ("load15_core", "mem_avail_pct"))
    used = None if left is None else round(100 - left)
    slow = "" if load is None else f"15분 부하가 코어의 {int(load) if load >= 10 else f'{math.floor(load * 10 + 0.5) / 10:.1f}'}배"
    waits = pcs.overloaded({"psi_mem60": sample.get("psi_mem60")}) and not pcs.overloaded({"load15_core": load})
    say = ("메모리를 기다리느라 늦다" if waits else "", slow, "" if used is None else f"메모리 {used}% 씀")
    res = _result(f"pc_busy:{r['name']}", not pcs.overloaded(sample), "info", " · ".join(filter(None, say)))
    res["say"] = {"fail": f"PC {name} 과부하", "ok": f"PC {name} 과부하 풀림"}
    low = pcs.overloaded({"mem_avail_pct": left})
    res["mem"] = _result(f"pc_mem:{r['name']}", not low, "info",
                         " · ".join(filter(None, (f"쓸 수 있는 메모리가 {100 - used}% 남았다", slow))) if low else "")
    res["mem"]["say"] = {"fail": f"PC {name} 메모리 {used}% 씀"}
    return res


def _pc_rows(data, now):
    """`pcs.read_state()` 값이 신선한 사전이면 그 보드 목록, 아니면 None(없음·낡음·꼴 이상 — 아무것도 안 바꾼다)."""
    import pcs
    if not isinstance(data, dict):
        return None
    ts = data.get("ts")
    if not isinstance(ts, (int, float)) or isinstance(ts, bool) or now - ts > pcs.STATE_FRESH_S:
        return None
    rows = data.get("pcs")
    if not isinstance(rows, list):
        return None
    return [r for r in rows if isinstance(r, dict) and isinstance(r.get("name"), str)]


def pc_results(data, now):
    """`pcs.json` 한 장 → `pc_up:`·`pc_setup:`·`pc_busy:`·`pc_disk:<이름>` 결과 목록(순수). 파일이 없거나 낡았으면 [].

    결과마다 `say = {"fail", "ok"}` 가 붙어 알림 제목이 점검 이름이 아니라 말이 된다(`_publish`).
    - `pc_up`   : 늘 켜 둠(`on_mode == "always"`)인 PC. ok 는 ssh 가 닿는가(`down` 까닭이 없음). 아직 안 잰 PC 는 안 낸다.
    - `pc_setup`: `pc_up` 과 같은 PC 중 `down` 이 아닌 것. ok 는 설정이 갖춰짐(`auth`·`agent` 까닭이 없음) — 손볼 것은 닿는 것과 따로 울린다.
    - `pc_busy` : 닿고 표본이 있는 PC. ok 는 과부하가 아님. 사람·조건이 뺀 PC(`pcs.TAKEN_OUT` 까닭)는 안 센다.
    - `pc_disk` : 닿고 디스크를 잰 세션 PC(이슈 #20676). ok 는 홈 디스크가 관제소 디스크의 주의 문턱(`statusbar.LIMITS`) 안. 일을 안 받는 동안에도
      센다 — 워크트리와 기록은 거기 쌓여 있다. 관제소 PC 의 디스크는 제 점검이 있다.
    - 사람이 빼 둔 PC(`off`)는 모두 안 낸다 — 빼 두고 끄는 일이 울리면 안 된다. 전원·사내망·PC 에서 닫음은 `pc_up`·`pc_setup` 만 센다
      (닿는지는 그대로 중요하고, 닫힌 채 돌아와도 복구 알림이 나가야 한다)."""
    import pcs
    out = []
    for r in _pc_rows(data, now) or ():
        name = r["name"]
        why = [x for x in (r.get("reasons") or []) if isinstance(x, dict)]
        codes = {x.get("code") for x in why}
        if "off" in codes:
            continue
        reach = bool(r.get("reach"))
        if r.get("on_mode") == "always" and "unseen" not in codes:
            down = "down" in codes
            word = next((x["word"] for x in why if x.get("word")), "닿지 않음")
            detail = ((why[0].get("text") if why else None) or f"{name} 에 닿지 않는다") if down else f"{name} 에 닿는다"
            res = _result(f"pc_up:{name}", not down, "high", detail)
            res["say"] = {"fail": f"PC {name} {word}", "ok": f"PC {name} 다시 닿음"}
            out.append(res)
            if not down:
                fix = [x.get("text") for x in why if x.get("code") in ("auth", "agent") and x.get("text")]
                res = _result(f"pc_setup:{name}", not {"auth", "agent"} & codes, "high",
                              " / ".join(fix) if fix else f"{name} 손볼 것 없음")
                res["say"] = {"fail": f"PC {name} 손볼 것", "ok": f"PC {name} 손볼 것 풀림"}
                out.append(res)
        sample = r.get("sample")
        if reach and isinstance(sample, dict) and not codes & set(pcs.TAKEN_OUT):
            out.append(_busy_result(r, sample))
        size, free = (sample.get("home_size"), sample.get("home_free")) if isinstance(sample, dict) else (None, None)
        if reach and size and free is not None and r.get("jobs") == "session" and r.get("ssh") != "local":
            import statusbar
            pct = round((size - free) * 100 / size)
            res = _result(f"pc_disk:{name}", not statusbar.judge("disk", pct), "high", f"{name} 홈 디스크 {pct}% · 남은 {free / (1 << 30):.0f}GB")
            res["say"] = {"fail": f"PC {name} 디스크 참", "ok": f"PC {name} 디스크 여유 생김"}
            out.append(res)
    return out


BUSY_SEEN = "_busy"             # {PC: {"seen": 마지막으로 본 때, "rang": 이 과부하로 울린 꼴(안 울렸으면 빈 글), "mem": 이 메모리 모자람으로 울렸다, "tries": {꼴: 발송이 진 횟수}}} — 곁 칸
BUSY_GAP_SEC = 15 * 60          # 이보다 오래 못 봤으면 이어진 시간을 지금부터 다시 센다(안전 막이)
_BUSY_TRIES = 3                 # 발송이 지면 다시 보내 보는 횟수 — `_CAP_TRIES` 와 같은 까닭이다


def _busy_rule():
    """`(설정 pc.overload_ring, 설정 pc.overload_hours, 한눈 알림에 이 관제소의 PC 를 보이는 폰이 있나)`. 못 읽으면 보이는 폰이 없는 것으로
    쳐 넘을 때마다 울린다 — 못 읽은 탓에 조용해지지 않게."""
    ring, hours, shown = "long", 2, False
    try:
        import defaults
        conn = tracker.connect()
        try:
            ring, hours = defaults.get(conn, "pc.overload_ring"), int(defaults.get(conn, "pc.overload_hours"))
            import glance
            shown = glance.shown(conn)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 과부하 알림의 설정이나 보이는 폰을 못 읽었다: {type(e).__name__}: {e}", file=sys.stderr)
    return ring, hours, shown


def _busy_turn(cell, over, mem_low, ring, hours, shown, now):
    """과부하를 이번 점검에서 어떻게 알리나 → `(동작, 새 칸)`. 순수 함수이고 표는 설계서 4.6(이슈 #20886)이다.

    `over`·`mem_low` 는 두 번 이어 본 답이다 — True 그렇다, False 아니다, None 한 점검만 벗어나 아직 모른다(그때는 안 울리고 기다린다).
    `cell` 은 곁 칸에 `since`(이 과부하가 굳은 때)를 얹은 것이다. 동작은 `mem`(메모리 글)·`every`(넘었다)·`long`(n시간째)·`note`(알림함에만)·빈 글.
    넘은 때만 보지 않고 「울렸어야 하는데 아직 안 울렸나」를 본다 — 보이던 폰이 도중에 없어져도 조용히 남지 않는다."""
    seen = cell.get("seen")
    if over is False:
        return "", {"seen": now}
    cell = {**cell, "seen": now}
    if seen is None or not 0 <= now - seen <= BUSY_GAP_SEC:     # 시계가 뒤로 간 때도 다시 센다
        cell["since"] = now
    fresh = "rang" not in cell
    rang = cell.setdefault("rang", "")
    if mem_low is False:
        cell.pop("mem", None)
        if rang == "mem":                       # 메모리 글은 거둔다 — 과부하가 이어지면 그 몫은 아직 안 울린 것이다
            rang = cell["rang"] = ""
    act = ""
    if over and ring != "off":
        if mem_low and not cell.get("mem"):
            act = "mem"
        elif not rang and (ring == "every" or not shown):
            act = "every"
        elif not rang and now - cell["since"] >= hours * 3600:
            act = "long"
    if act:
        cell["rang"] = rang or act              # 과부하로 울린 뒤의 메모리 글은 앞의 울림을 지우지 않는다
    if act == "mem":
        cell["mem"] = True
    return act or ("note" if fresh else ""), cell


def _held(st, res):
    """두 번 이어 본 답(`_busy_turn` 의 `over`·`mem_low`) — 상태가 실패인데 이번 점검만 괜찮으면 None."""
    bad = (st.get(res["name"]) or {}).get("status") == "fail"
    return None if bad and res["ok"] else bad


def _busy_step(st, now, res, was, rule):
    """과부하 결과 하나를 `_busy_turn` 의 답대로 알리고 곁 칸을 적는다. `was` 는 이번 점검 앞의 상태 칸이다."""
    pc, mem = res["name"].split(":", 1)[1], res["mem"]
    side = st.setdefault(BUSY_SEEN, {})
    # 곁 칸이 없는데 이미 과부하 중이면 이 규칙이 서기 전의 관제소가 넘은 때 울린 것이다
    old = side.get(pc) or ({"rang": "every"} if (was or {}).get("status") == "fail" else {})
    box = st.get(res["name"]) or {}
    act, cell = _busy_turn({**old, "since": box.get("since")}, _held(st, res), _held(st, mem), *rule, now)
    since = cell.pop("since", None)
    if since is not None:
        box["since"] = since
    url = f"{config.OPS_SVC_BASE}/infra/pc"
    if act == "note":
        _publish("to_fail", res, url=url, suppress="brief")
    elif act:
        start, told, refs = since, res, None
        if act == "mem":
            start, told, refs = st[mem["name"]]["since"], mem, {"check": mem["name"]}
        elif act == "long":
            told = {**res, "say": {"fail": f"{res['say']['fail']} {int((now - since) // 3600)}시간째"}}
            refs = {"check": res["name"]}
        # 열쇠의 앞 두 칸이 폰에서 장을 바꿔 끼는 대상이다(`pushrules.target`) — 한 PC 의 장은 하나다
        if not _publish("to_fail", told, url=url, once=f"pc_busy:{pc}:{act}:{start}", refs=refs):
            n = (old.get("tries") or {}).get(act, 0) + 1
            if n < _BUSY_TRIES:                     # 다음 점검에 다시 보낸다 — 안 울린 것으로 되돌린다
                cell["rang"] = old.get("rang", "")
                if act == "mem":
                    del cell["mem"]
            cell["tries"] = {**(old.get("tries") or {}), act: n % _BUSY_TRIES}
    side[pc] = cell


def pc_round(st, now, data, skip=()):
    """PC 결과를 연속 두 번 같은 관찰일 때만 `transition` 에 넘긴다. 다룬 이름 목록을 돌려준다.

    `data` 가 없거나 낡았으면 아무것도 안 바꾼다. 신선하면 보드에서 사라진 PC 의 칸을 지우고, 이번에 결과가
    없는 PC(빼 둠 등)의 `confirm` 셈은 버린다 — 떨어져 있던 두 관찰을 이어진 것으로 세지 않는다. `skip` 의 PC 는 닿는지를 여기서 안 본다(`lost_round`).
    과부하는 넘은 때가 아니라 `_busy_step` 이 정한 때 울린다. 풀림은 나머지처럼 적는다."""
    rows = _pc_rows(data, now)
    if rows is None:
        return []
    results = [r for r in pc_results(data, now) if r["name"] not in {f"pc_up:{pc}" for pc in skip}]
    names, mems = [r["name"] for r in results], [r["mem"]["name"] for r in results if "mem" in r]
    live = {r["name"] for r in rows}
    held = set(st) | set(st.get("_streak") or {})
    state.forget(st, [k for k in held if k.startswith(PC_PREFIXES) and k.split(":", 1)[1] not in live])
    for k in list(st.get("_streak") or {}):
        if k.startswith(PC_PREFIXES) and k not in names and k not in mems:
            del st["_streak"][k]
    if BUSY_SEEN in st:
        st[BUSY_SEEN] = {pc: v for pc, v in st[BUSY_SEEN].items() if pc in live}
    rule = _busy_rule() if mems else None

    def step(res):
        ok = state.confirm(st, res["name"], res["ok"])
        return None if ok is None else state.transition(st, res["name"], ok, now)
    for res in results:
        was = st.get(res["name"])
        ev = step(res)
        if ev and not (ev == "to_fail" and "mem" in res):
            _publish(ev, res, url=f"{config.OPS_SVC_BASE}/infra/pc")
        if "mem" in res:
            step(res["mem"])
            _busy_step(st, now, res, was, rule)
    return names


PC_CAP_SEEN = "_pc_cap"         # {PC: {까닭 코드: 마지막으로 알린 날, 또는 발송이 실패한 [날, 횟수]}} — 점검 칸이 아니라 `_streak` 과 같은 곁 칸이다
_CAP_WORDS = {"cap_day": ("오늘", "자정까지 새 일을 안 보낸다(하던 이슈는 이어진다)"),
              "cap_hour": ("1시간", "최근 1시간의 양이 줄 때까지 새 일을 안 보낸다(하던 이슈는 이어진다)")}
_CAP_TRIES = 3                  # 폰에 다시 보내 보는 횟수. 켠 발송처가 없는 관제소는 늘 실패라 종일 되풀이하지 않는다


def _within(v, top):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < top


def _cap_hits(row, today):
    """보드 한 줄에서 넘은 한도(`pcnet.over`). 파일에서 읽은 값이라 형이 어긋나면 안 잰 것이다. 하루 합은 마지막 표본이 오늘일 때만 믿는다."""
    import pcnet
    t = row.get("traffic")
    caps = {k: v for k in ("net_cap_gb", "net_hour_gb") if type(v := row.get(k)) is int and v > 0}
    if not isinstance(t, dict) or not all(_within(t.get(k), 1 << 80) for k in ("day", "hour")):
        return []
    at = t.get("at")
    fresh = _within(at, 1 << 36) and time.strftime("%Y-%m-%d", time.localtime(at)) == today
    return [h for h in pcnet.over(caps, t) if fresh or h["code"] != "cap_day"]


def pc_cap_round(st, now, data):
    """트래픽 한도를 넘은 PC 를 한도마다 하루 한 번 알린다(이슈 #20768). 이번에 알린 `"<PC>:<코드>"` 목록을 돌려준다.

    `state.transition` 을 안 쓴다 — 풀림 알림이 없고, 같은 날 풀렸다 다시 넘어도 다시 안 울린다. 지금 닿는지는 안 보고(쓴 양은 남는다)
    빼 둔 PC 만 건너뛴다. 발송이 실패하면 다음 회차에 다시 보내되 하루 `_CAP_TRIES` 번까지고 알림함에는 한 행이다.
    1시간 한도는 자정을 걸친 한 시간을 두 날에 나눠 울리지 않는다 — 어제 알렸으면 자정 뒤 한 시간은 건너뛴다. `data` 가 없거나 낡았으면 아무것도 안 바꾼다."""
    import pcnet
    rows = _pc_rows(data, now)
    if rows is None:
        return []
    clock = time.localtime(now)
    today = time.strftime("%Y-%m-%d", clock)
    eve = (datetime.date(*clock[:3]) - datetime.timedelta(days=1)).isoformat() if clock.tm_hour == 0 else None
    was = st.get(PC_CAP_SEEN)
    live = {r["name"] for r in rows}
    seen = {pc: dict(v) for pc, v in (was.items() if isinstance(was, dict) else ()) if pc in live and isinstance(v, dict)}
    told = []
    for r in rows:
        name, why = r["name"], r.get("reasons")
        if any(isinstance(x, dict) and x.get("code") == "off" for x in (why if isinstance(why, list) else ())):
            continue
        for hit in _cap_hits(r, today):
            code = hit["code"]
            last = seen.get(name, {}).get(code)
            if last == today or (code == "cap_hour" and eve and last == eve):
                continue
            word, held = _CAP_WORDS[code]
            then = "알리기만 하기로 해 일은 그대로 간다" if r.get("net_over") == "alert" else held
            res = _result(f"pc_cap:{name}", False, "high", f"{pcnet.gb(hit['used'])} / {hit['cap']} GB — {then}")
            res["say"] = {"fail": f"PC {name} {word} 트래픽 한도 넘음"}
            if _publish("to_fail", res, url=f"{config.OPS_SVC_BASE}/infra/pc", once=f"pc_cap:{name}:{code}:{today}"):
                seen.setdefault(name, {})[code] = today
                told.append(f"{name}:{code}")
            else:
                n = next((k + 1 for k in range(1, _CAP_TRIES) if last == [today, k]), 1)
                seen.setdefault(name, {})[code] = today if n >= _CAP_TRIES else [today, n]
    if seen:
        st[PC_CAP_SEEN] = seen
    else:
        st.pop(PC_CAP_SEEN, None)
    return told


LOST_SEEN = "_lost"         # {PC: 끊긴 것을 처음 본 epoch}
HELD_PREFIX = "pc_held:"


def _moves(now):
    """→ `(세션을 받는 작업자들의 형편, 알릴 분)`. 없으면 DB 를 안 연다."""
    import pclink
    if not pclink.wants_any():
        return {}, 0
    import defaults
    import pcmove
    conn = tracker.connect()
    try:
        got = {pc: f for pc, f in pcmove.look(conn, now).items() if f["seen"]}         # 이어진 적이 없는 PC 는 `pc_round` 가 닿는지만 본다
        off = _put_aside(conn, now) if got else ()
        return {pc: {**f, "off": pc in off} for pc, f in got.items()}, int(defaults.get(conn, "link.alert_min"))
    finally:
        conn.close()


def _put_aside(conn, now):
    """사람이 빼 둔 PC 의 이름들."""
    import pcs
    return {r["name"] for r in pcs.rows(conn) if pcs.is_off(r, now)}


def _gone_sec(st, pc, f, now):
    """끊긴 지 몇 초인가. 허가의 때를 알면 그것이고, 모르면 마지막 산 목록과 이 점검이 처음 본 때 가운데 늦은 쪽이다 — 자다 깬 관제소가 곧바로 울리지 않게."""
    first = st.setdefault(LOST_SEEN, {}).setdefault(pc, now)
    return f["age"] if isinstance(f["age"], int) else now - first if f["heard"] is None else min(f["heard"], now - first)


def _pick_actions(f, url):
    """끊긴 PC 알림의 단추(이슈 #20676) — 옮길지 사람이 고를 차례면 「옮긴다」와 「기다린다」, 저절로 옮길 것이면 「기다린다」다. 누르면 그쪽을 가리킨 화면이 열릴 뿐이고
    (`&pick=`, `web/pcmove.js`) 정하는 것도, 꺼진 것을 봤다는 말도 그 화면에서 한다. 몸통이 가는 곳과 같은 「이슈 보기」는 단추 둘만 서는 발송처가 뺀다."""
    import pcmove
    if f["hub"] is not False or not pcmove.GOES:
        return []
    said = [pcmove.shown(x) for x in (f["issues"] or {}).values()]
    sides = (("옮긴다", "move"), ("기다린다", "wait")) if any(what == pcmove.ASKING for what, _why in said) else (
        (("기다린다", "wait"),) if any(what == pcmove.MOVING or (what, why) == (pcmove.NOTHING, "early") for what, why in said) else ())
    acts = [{"action": "view", "label": label, "url": f"{url}&pick={side}"} for label, side in sides]
    return [*acts, {"action": "view", "label": "이슈 보기", "url": url}] if acts else []


def lost_round(st, now, moves, alert_min):
    """세션을 받는 작업자(`_moves`)가 끊겼거나 돌아왔거나 옮긴 세션이 안 멈추면 알린다. 끊긴 한 번에 한 장이고, 한 PC 의 알림은 폰에서 앞 것을 갈아 끼운다.

    「가끔 켬」과 빼 둔 PC 는 도는 세션이 있을 때만 울린다(몇인지 모르면 울린다): 새 일만 안 받을 뿐 거기서 돌던 이슈는 옮겨진다. 관제소의 망이 끊긴 때와 모르는 때는
    아무것도 안 바꾼다."""
    held = {k for k in (*st, *(st.get("_streak") or {})) if k.startswith(HELD_PREFIX)}
    state.forget(st, [k for k in held if k[len(HELD_PREFIX):] not in moves])
    for pc in list(st.get(LOST_SEEN) or ()):
        if pc not in moves or moves[pc]["lost"] is False:
            del st[LOST_SEEN][pc]
    if not moves:
        st.pop(LOST_SEEN, None)
        return
    import pclink
    import pcmove
    for pc, f in moves.items():
        name, url = f"pc_up:{pc}", f"{config.OPS_SVC_BASE}/issues?pc={pc}"

        def tell(name, ok, title, body):
            ev = state.transition(st, name, ok, now)
            if ev:
                _publish(ev, {**_result(name, ok, "high", body), "say": {"ok" if ok else "fail": title}}, url=url, slot=f"wd.pc.{pc}",
                         **({"actions": acts} if (acts := [] if ok else _pick_actions(f, url)) else {}))
        if f["lost"] is None:
            continue
        if not alert_min:
            state.forget(st, [name])
        elif f["lost"] is False:
            was = st.get(name) or {}                # 끊김을 알린 적이 있을 때만 다시 닿음을 낸다
            tell(name, True, *pcmove.back_text(pc, f, was["since"] if was.get("status") == "fail" else None))
        elif f["hub"] is not True and (f["on"] == "always" and not f["off"] or f["running"] != 0) and _gone_sec(st, pc, f, now) >= alert_min * 60:
            tell(name, False, *pcmove.lost_text(pc, f, now))
        if f["lost"] is False:
            stuck = f["link"]["state"] == pclink.HELD
            ok = state.confirm(st, HELD_PREFIX + pc, not stuck)
            if ok is not None:
                tell(HELD_PREFIX + pc, ok, f"{pc} 의 옮긴 세션이 {'멈췄다' if ok else '안 멈춘다'}",
                     "다시 일을 시킨다" if ok else f"{f['link']['why'].split(': ')[0]}. 멈출 때까지 그 PC 에는 일을 안 시킨다")        # 뒤의 세션 번호는 알림의 손질이 지운다


# ── 규칙 점검(이슈 #20293 판 2) ───────────────────────────────────────────

RULES_PREFIX = "rules:"
ALERT_TTL_S = 1800      # 알림이 받아 쓰는 「전체」 재기 캐시 나이 상한 — 넘거나 없으면 tick 이 동기로 잰다(안전 막이, 설계 빈 곳 11)


def _rules_data():
    """「전체」 재기 결과 — 캐시가 `ALERT_TTL_S` 안이면 그것, 아니면 기다려 잰다. `rules.cached` 를 쓰지 않는다 — 낡은 값을
    내고 데몬 스레드로 다시 재는데 tick 프로세스는 곧 끝나 그 재기를 잃는다."""
    import cache
    import rules
    import tracker
    conn = tracker.connect()
    try:
        lim = rules.limits(conn)
    finally:
        conn.close()
    name = rules.cache_name(None, lim)
    hit = cache.load(name, ttl=ALERT_TTL_S)
    if hit:
        return hit[0]
    rows, _age, err, _refreshing = cache.cached(name, lambda: rules.measure(None, lim=lim), fresh=True, ttl=rules.TTL_S)
    # 재기가 실패하면 `cache.cached` 는 낡은 파일이 있을 때 그 값을 오류와 함께 낸다 — 며칠 묵은 값으로 전이를
    # 만들지 않도록 관찰 없음(None)으로 접는다(`ALERT_TTL_S` 가 이 길에서도 나이 상한이 되게).
    return None if err else rows


def _rules_result(key, name, fix, first):
    res = _result(RULES_PREFIX + (key or "common"), fix == 0, "info",
                  f"고칠 것 {fix}" + (f" — {first['title']}" if first else ""))
    head = f"{name} {first['title']}" + (f" 외 {fix - 1}" if fix > 1 else "") if first else name
    res["say"] = {"fail": f"규칙에 고칠 것이 생겼다 — {head}", "ok": f"규칙 고칠 것이 풀렸다 — {name}"}
    res["word"] = scope.word_of(key) if key else scope.NONE
    return res


def rules_results(got):
    """재기 결과 → 점검 결과 — 공통 하나와 저장소마다 하나. 재기 오류인 저장소는 결과가 없다(관찰 없음, 설계 빈 곳 7)."""
    c = got["common"]
    first = next(({"title": p["title"], "kind": p["kind"]} for p in c["problems"] if p["st"] == "fix"), None)
    out = [_rules_result("", "공통", c["fix"], first)]
    for s in got.get("repos") or ():
        if not s.get("error"):
            out.append(_rules_result(s["key"], s["name"], s["fix"], s.get("first")))
    return out


def rules_round(st, now, got):
    """규칙 결과를 `transition` 에 넘긴다(연속 두 번 세기 없음 — 재기는 흔들리지 않는다). 등록에서 빠진 저장소의 칸은 지운다.
    재기 오류인 저장소는 결과가 없어 칸이 그대로다(ok 도 fail 도 아닌 관찰 없음).
    점검 줄(`checks`)에는 싣지 않는다 — 규칙 문제는 기반 시설 고장이 아니다(설계 빈 곳 10)."""
    if not got:
        return []
    results = rules_results(got)
    live = {RULES_PREFIX + "common"} | {RULES_PREFIX + s["key"] for s in got.get("repos") or ()}
    state.forget(st, [k for k in list(st) if isinstance(k, str) and k.startswith(RULES_PREFIX) and k not in live])
    for res in results:
        ev = state.transition(st, res["name"], res["ok"], now)
        if ev:
            _publish(ev, res, url=f"{config.OPS_SVC_BASE}/rules?repo={res['word']}")
    return [r["name"] for r in results]


# ── 받은 곳 모르는 인계(이슈 #20416) ───────────────────────────────────────

HANDOFF_CHECK = "handoff_unknown"


def handoff_result(ids):
    """받은 곳 모르는 인계 id 목록 → 점검 결과. 끝난 이슈가 목록에 「막힘 · 받은 이슈 모름」으로 서는 갈래를 사람이 짚기 전에 알린다 —
    #20404·#20414·#20416 이 그 갈래(팀으로 올림, 이미 있는 이슈, 사람 몫)를 사람이 하나씩 짚은 뒤에야 고쳤다."""
    n = len(ids)
    head = f"#{ids[0]}" + (f" 외 {n - 1}" if n > 1 else "") if ids else ""
    res = _result(HANDOFF_CHECK, n == 0, "info",
                  f"받은 곳 모르는 인계 {n}건" + (f" — {head}(받은 이슈면 issue-close <번호> --end 인계 --to <N>, 사람 몫이면 --to 사람,"
                                                 " 둘 다 아니면 donefacts 가 못 읽는 새 갈래다)" if n else ""))
    res["say"] = {"fail": f"끝난 이슈가 막힘으로 선다 — 받은 곳 모르는 인계 {head}", "ok": "받은 곳 모르는 인계가 없어졌다"}
    res["first"] = ids[0] if ids else None
    return res


def _handoff_ids(today):
    """`donefacts.unknown_handoffs` — 트래커를 잠깐 열어 잰다(규칙 점검의 `_rules_data` 와 같은 자리, 시험이 갈음한다)."""
    import donefacts
    import tracker
    conn = tracker.connect()
    try:
        return donefacts.unknown_handoffs(conn, today)
    finally:
        conn.close()


def handoff_round(st, now, ids):
    """받은 곳 모르는 인계 id 목록(`_handoff_ids`)을 전이 때만 알린다(연속 두 번 세기 없음 — DB 재기는 흔들리지 않는다). None 이면 관찰
    없음이라 칸이 그대로다. 점검 줄(`checks`)에는 싣지 않는다 — 규칙 점검과 같이 기반 시설 고장이 아니다."""
    if ids is None:
        return None
    res = handoff_result(ids)
    ev = state.transition(st, res["name"], res["ok"], now)
    if ev:
        url = f"{config.OPS_SVC_BASE}/issues/{res['first']}" if res["first"] else f"{config.OPS_SVC_BASE}/issues"
        _publish(ev, res, url=url)
    return res


# ── 느려짐(이슈 #20671) ───────────────────────────────────────────────────

SPEED_CHECK = "nav_speed"
SPEED_DAY = "_speed_day"                    # 마지막으로 본 날 — 점검 칸이 아니라 `_streak` 과 같은 곁 칸이다
SPEED_PATH = "/settings?at=speed.alert_s"   # `retract._watch_fail` 이 이 주소로 실패와 복구를 짝짓는다


def speed_result(ms, limit_s):
    """그날 새로 연 이동의 첫 바이트(ms) 목록 → 점검 결과, `SPEED_MIN_MOVES` 에 못 미치면 None(관찰 없음)."""
    if len(ms) < SPEED_MIN_MOVES:
        return None
    med = statistics.median(ms) / 1000
    slow = round(sum(v > 1000 for v in ms) / len(ms) * 100)
    res = _result(SPEED_CHECK, med <= limit_s, "high",
                  f"오늘 새로 연 화면 {len(ms)}번의 응답 시간 가운데 값이 {med:.2f}초다(기준 {limit_s:g}초). 1초를 넘긴 것은 {slow}%다")
    res["say"] = {"fail": "관제소 화면이 느려졌다", "ok": "관제소 화면이 다시 빨라졌다"}
    return res


def _speed_limit():
    """설정 `speed.alert_s`(초) — 0 이면 끔."""
    import defaults
    conn = tracker.connect()
    try:
        return float(defaults.get(conn, "speed.alert_s"))
    finally:
        conn.close()


def _speed_moves(day):
    """그날 새로 연 이동의 첫 바이트(ms) 목록. 로그가 아직 없는 설치는 빈 목록이다."""
    if not os.path.isfile(OPS_LOG):
        return []
    return [r["ttfb"] for r in navlog.load(OPS_LOG, since=day, until=day) if navlog.served(r)]


def speed_round(st, now, limit_s, moves):
    """하루 한 번 `SPEED_HOUR` 뒤 첫 회차에 그날의 이동(`moves(날)`)을 견주어 전이 때만 알린다. 그날 이미 봤거나 아직 이르면 로그를
    읽지 않는다. 이동이 모자란 날은 상태를 안 바꾼다. 끄면 칸을 지운다 — 다시 켰을 때 옛 상태로 복구 알림을 내지 않는다.
    점검 줄(`checks`)에는 싣지 않는다 — 하루 한 번 재는 값이라 지금 상태로 읽히면 안 된다."""
    if not limit_s:
        state.forget(st, [SPEED_CHECK])
        st.pop(SPEED_DAY, None)
        return None
    at = time.localtime(now)
    day = time.strftime("%Y-%m-%d", at)
    if at.tm_hour < SPEED_HOUR or st.get(SPEED_DAY) == day:
        return None
    res = speed_result(moves(day), limit_s)
    st[SPEED_DAY] = day
    if res is None:
        return None
    ev = state.transition(st, res["name"], res["ok"], now)
    if ev:
        _publish(ev, res, url=config.OPS_SVC_BASE + SPEED_PATH)
    return res


GATE_PREFIX = "gate_time:"
GATE_DAY = "_gate_day"                      # 마지막으로 본 날 — `SPEED_DAY` 와 같은 곁 칸이다
GATE_TOLD = "_gate_told"                    # {점검 이름: 마지막으로 알린 때} — 길어진 채면 한 주 뒤 다시 알린다
GATE_DAYS, GATE_MIN_RUNS, GATE_AGAIN_SEC = 7, 8, 7 * 86400
GATE_PATH = "/settings?at=gate.alert_min&gate="


def gate_result(key, name, mins, limit_min):
    """한 저장소의 게이트 시간(분) 목록 → 점검 결과, `GATE_MIN_RUNS` 에 못 미치면 None(관찰 없음)."""
    if len(mins) < GATE_MIN_RUNS:
        return None
    med, over = statistics.median(mins), sum(m > limit_min for m in mins)
    res = _result(GATE_PREFIX + key, med <= limit_min, "high",
                  f"지난 {GATE_DAYS}일 {name} {len(mins)}번의 시간 가운데 값이 {med:.1f}분이다(기준 {limit_min:g}분). 기준을 넘긴 것은 {over}번이다")
    res["say"] = {"fail": f"{name} 시간이 길어졌다", "ok": f"{name} 시간이 다시 짧아졌다"}
    return res


def _gate_limit():
    """설정 `gate.alert_min`(분) — 0 이면 끔."""
    import defaults
    conn = tracker.connect()
    try:
        return float(defaults.get(conn, "gate.alert_min"))
    finally:
        conn.close()


def _gate_runs(now):
    """`{열쇠: (이름, 분 목록)}` — 지난 `GATE_DAYS` 일에 끝난 머지 게이트. 짧은 점검이 따로 있는 저장소는 전체 시험과 짧은 점검을 가른다. 건너뛴
    게이트와 앞 요청에 함께 탄 요청(시작 때가 빈 것)은 뺀다. 전체 시험이 짧은 점검에서 멈춘 판도 뺀다 — 몇 분 만에 끝나 가운데값을 낮춘다."""
    since = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now - GATE_DAYS * 86400))
    conn = tracker.connect()
    try:
        rows = conn.execute(
            "SELECT r.repo, p.gate_profile, (julianday(p.gate_end_at) - julianday(p.gate_start_at)) * 1440 AS mins FROM merge_progress p"
            " JOIN merge_request r ON r.id=p.mr_id WHERE p.gate_end_at>=? AND p.gate_start_at<>'' AND COALESCE(p.gate_skipped, 0)=0"
            " AND (p.gate_profile LIKE '%-quick' OR NOT EXISTS (SELECT 1 FROM merge_stage s WHERE s.mr_id=p.mr_id AND s.result='fail'"
            " AND s.name IN ('짧은점검', 'pubgate', '개인점검', 'spk')))"
            " ORDER BY r.repo, p.gate_profile", (since,)).fetchall()
    finally:
        conn.close()
    out = {}
    for repo, profile, mins in rows:
        spec = config.MERGE_REPOS.get(repo)
        if spec is None or mins is None:
            continue
        quick = (profile or "").endswith("-quick")
        what = "짧은 점검" if quick else "전체 시험 게이트" if spec.get("quick") else "머지 게이트"
        out.setdefault(repo + ("-quick" if quick else ""), (f"{spec.get('label') or repo} {what}", []))[1].append(mins)
    return out


def gate_round(st, now, limit_min, runs):
    """하루 한 번 `SPEED_HOUR` 뒤 첫 회차에 저장소마다의 게이트 시간(`runs(now)`)을 견주어 전이 때 알리고, 길어진 채면 한 주에 한 번 다시
    알린다 → 본 결과들. 끄면 칸을 지운다(`speed_round` 와 같은 까닭)."""
    if not limit_min:
        state.forget(st, [k for k in st if k.startswith(GATE_PREFIX)])
        st.pop(GATE_DAY, None)
        st.pop(GATE_TOLD, None)
        return []
    at = time.localtime(now)
    day = time.strftime("%Y-%m-%d", at)
    if at.tm_hour < SPEED_HOUR or st.get(GATE_DAY) == day:
        return []
    got = [r for r in (gate_result(key, name, mins, limit_min) for key, (name, mins) in runs(now).items()) if r]
    st[GATE_DAY] = day
    told = st.setdefault(GATE_TOLD, {})
    for res in got:
        ev, name = state.transition(st, res["name"], res["ok"], now), res["name"]
        if not ev and not res["ok"] and now - told.get(name, now) >= GATE_AGAIN_SEC:
            ev = "to_fail"
        if ev:
            told[name] = now
            _publish(ev, res, url=config.OPS_SVC_BASE + GATE_PATH + name.removeprefix(GATE_PREFIX))
    return got


def run(now=None):
    """점검 한 회차 — 전이 때만 알리고, 결과를 `config.SELFCHECK_SNAPSHOT_PATH` 에 `{ts, checks}` 로 남긴다."""
    now = int(time.time()) if now is None else now
    results = gather(now)
    st = state.load(config.SELFCHECK_STATE_PATH)
    for res in results:
        ev = state.transition(st, res["name"], res["ok"], now)
        if ev:
            _publish(ev, res, url=config.OPS_SVC_BASE + res["path"] if res.get("path") else None)
    try:
        moves, alert_min = _moves(now)
        lost_round(st, now, moves, alert_min)
    except Exception as e:  # noqa: BLE001 — 못 봤으면 그 PC 는 닿는지만 본다
        moves = {}
        print(f"[watch] 끊긴 PC 점검 실패: {type(e).__name__}: {e}", file=sys.stderr)
    try:
        import pcs
        pc_round(st, now, pcs.read_state(), skip=moves)    # PC 결과는 점검 줄(`checks`)에 안 싣는다 — 알림과 전이만
    except Exception as e:  # noqa: BLE001 — PC 점검이 깨져도 핵심 점검의 상태 저장은 간다
        print(f"[watch] PC 점검 실패: {e}", file=sys.stderr)
    try:
        import pcs
        pc_cap_round(st, now, pcs.read_state())     # 트래픽 한도(이슈 #20768) — 알림만
    except Exception as e:  # noqa: BLE001 — 트래픽 점검이 깨져도 핵심 점검의 상태 저장은 간다
        print(f"[watch] PC 트래픽 점검 실패: {type(e).__name__}: {e}", file=sys.stderr)
    try:
        rules_round(st, now, _rules_data())     # 규칙 화면의 고칠 것(이슈 #20293 판 2) — 전이·알림만
    except Exception as e:  # noqa: BLE001 — 규칙 재기가 깨져도 핵심 점검의 상태 저장은 간다
        print(f"[watch] 규칙 점검 실패: {e}", file=sys.stderr)
    try:
        handoff_round(st, now, _handoff_ids(time.strftime("%Y-%m-%d", time.localtime(now))))   # 끝난 이슈 막힘 그물(이슈 #20416) — 전이·알림만
    except Exception as e:  # noqa: BLE001 — 인계 재기가 깨져도 핵심 점검의 상태 저장은 간다
        print(f"[watch] 인계 점검 실패: {e}", file=sys.stderr)
    try:
        speed_round(st, now, _speed_limit(), _speed_moves)      # 화면이 느려졌나(이슈 #20671) — 전이·알림만
    except Exception as e:  # noqa: BLE001 — 이동 기록을 못 읽어도 핵심 점검의 상태 저장은 간다
        print(f"[watch] 느려짐 점검 실패: {e}", file=sys.stderr)
    try:
        gate_round(st, now, _gate_limit(), _gate_runs)          # 머지 게이트가 길어졌나(이슈 #20816) — 전이·알림만
    except Exception as e:  # noqa: BLE001 — 게이트 기록을 못 읽어도 핵심 점검의 상태 저장은 간다
        print(f"[watch] 게이트 시간 점검 실패: {e}", file=sys.stderr)
    state.save(config.SELFCHECK_STATE_PATH, st)
    path = config.SELFCHECK_SNAPSHOT_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"ts": now, "checks": results}, f, ensure_ascii=False)
    os.replace(tmp, path)
    return results


def latest():
    """마지막 회차 결과 `{ts, checks}` 또는 None — **어떤 실패도 None 이다**(화면이 죽지 않게)."""
    try:
        with open(config.SELFCHECK_SNAPSHOT_PATH, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:  # noqa: BLE001 — 못 읽으면 '없음' 이지 화면 사망이 아니다
        return None
    return data if isinstance(data, dict) else None


def checks(ref_ts=None):
    """화면이 이어 붙일 점검 줄 — 마지막 결과가 `ref_ts`(기본: 지금)보다 `config.SNAPSHOT_STALE_SEC` 넘게
    낡았거나 시각이 없으면 줄마다 실패(ok=False, 「자체 점검 결과가 낡았다」)로 바꾼다. 결과가 없으면 [].

    **왜 바꾸나**(이슈 #1051 리뷰): `run` 이 회차마다 죽으면(import 실패, `state_backup.latest()`·`state.save`
    예외 — `tick.main` 이 삼킨다) 결과 파일은 마지막 성공에 멈춘다. home 현황이 새 시각으로 그 「백업 정상」
    을 이어 붙이면 화면의 낡음 판정(home 스냅숏 `ts` 만 본다)을 그대로 통과해 신선한 초록이 된다. 옮기기
    전에는 같은 실패가 스냅숏 전체를 낡게 만들어 정직하게 「모름」 이었다. 줄을 빼지 않고 실패로 바꾸는
    것은 줄 수와 순서를 지키면서 「안 돌고 있다」 를 사람 눈에 닿게 하려는 것이다."""
    data = latest()
    rows = [c for c in ((data or {}).get("checks") or []) if isinstance(c, dict)]
    if not rows:
        return []
    ref = int(time.time()) if ref_ts is None else ref_ts
    ts = data.get("ts")
    if isinstance(ts, (int, float)) and not isinstance(ts, bool) and ref - ts <= config.SNAPSHOT_STALE_SEC:
        return rows
    why = (f"자체 점검 결과가 낡았다(마지막 결과 {_age_text(ref - ts)} 전)"
           if isinstance(ts, (int, float)) and not isinstance(ts, bool)
           else "자체 점검 결과가 낡았다(시각 없음)")
    return [_result(str(c.get("name") or "?"), False, c.get("severity") or "high", why)
            for c in rows]
