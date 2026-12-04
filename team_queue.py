"""팀 머지 큐 상태 기계 — 팀 콘솔 P5(이슈 #1161, 하위 설계 4 의 5절·7절).

제출 한 건(`merge_submission`)이 지나는 길은 셋이다: 머지 실행기의 준비(`merge_prepare`) → 제출자 실행기의
게이트(`gate`) → 머지 실행기의 착지(`merge_land`). 이 모듈은 콘솔 쪽 몫만 한다 — 제출을 받고(`receive`), 머지
실행기가 비었을 때 다음 팀 일을 고르고(`next_team_work`), 실행기가 보고한 결과를 제출 칸에 옮긴다(기록 몫
`record_*`, `work.register(kind, None, record=…)` 로 붙는다). git 일은 실행기 몫이다(`team_merge_exec`).

제출의 단계는 칸으로 읽는다.
- 승인 대기: `state='waiting'`(팀 설정 `team_merge.auto` 가 꺼져 있을 때).
- 준비 전: `state='approved'`, `m_sha` 없음. 준비를 내주면 `work_id` 가 그 `merge_prepare` 일이다.
- 게이트 중: `state='running'`, `m_sha` 있음, `gated_at` 없음. `work_id` 는 지금 맡은 `gate` 일.
- 착지 대기: `state='running'`, `gated_at` 있음(그 M 의 초록이 닿은 시각 — 착지 순서). `work_id` 는 비었고, 착지를
  내주면 그 `merge_land` 일이다. 착지한 제출의 `work_id` 는 그 제출을 착지시킨 `merge_land` 일로 남는다(`merge_after`
  가 「지난 merge_after 뒤 착지」를 이 번호로 가른다). 늦은 확인으로 착지한 제출도 같다.
- 보류: `held_by`(관리자 id)·`hold_at`. 준비·착지를 내주지 않는다. 풀면 초록이 있던 제출은 `gated_at=푼 시각`(줄 끝).
- 착지 예약(5.5): `reserved=1`(`RESERVED`) 이면 그 저장소는 이 제출만 착지한다 — 저장소마다 하나. 예약이 이미 있을 때
  세 번째로 밀린 제출은 `reserved=2`(`RESERVE_WAIT`, 예약 줄)로 서서, 예약이 풀릴 때 번호 순으로 예약을 받는다.
- 머지 실행기 확인 불가: `uncertain`(시각) — 그 제출을 맡은 `merge_land` 가 결과 없이 `uncertain` 이 됐다. 그동안 그
  머지 실행기에는 팀 일을 내주지 않는다(판정은 일 표의 `uncertain` 인 `merge_land` 로 한다).

팀 락 일(`merge_prepare`·`merge_land`·`merge_after`)은 큐에 미리 쌓지 않는다. 머지 실행기가 비면 내주는 쪽(`work.lease`)이
`next_team_work` 로 하나를 골라 넣고, **같은 트랜잭션에서** `note_issued` 로 내준 표시를 한다 — 결과가 기록되기 전에
같은 제출을 다시 고르지 않게 하는 표시다.

실행기 결과의 꼴(기록 몫이 읽는 것):
- `merge_prepare`: 셋 가운데 하나 — `prepared`(참)와 `m_sha`(sha 글자) · `conflict`(충돌 파일 목록) · `not_done`(사유)
  (팀 락 flock 을 못 잡았거나 재기 때 「끝나지 않음」 — 실패로 치지 않는다).
- `gate`: 키 `verdict`(`green`·`red`·`infra`), `sha`(게이트한 sha), `tail`(출력 꼬리), `secs`(초), `where`(`local`),
  `manifest`(게이트가 읽은 `origin/<base>` 선언의 `sha`·`text` — 앞 판 실행기에는 없다, `_gate_spec`).
- `merge_land`: 키 하나 — `landed`(push 한 sha 글자) · `regate`(새 m_sha 글자) · `conflict`(충돌 파일 목록) ·
  `not_done`(사유). push 자격 거절(401·403)은 끝 상태 `failed` 에 `class` 가 `"push-auth"`(사유는 `error`). 재기 때
  잰 결과(Y14)도 같은 꼴로 온다(`landed` 또는 `failed`).
- `merge_after`: `ran`(돌린 `command` 작업마다 `key`·`ok`·`detail` 사전의 목록)과 `launch`(콘솔이 띄울 `session`·`plugin`
  작업 키 목록). 실행기는 페이로드 `tasks`(켜진 작업 키) 가운데 `command` 작업만 돌린다(preflight F7). 팀 락 flock 을 못 잡았으면 키 `not_done`(사유) —
  착지 표시를 되돌려 다음에 같은 착지로 다시 고른다.
- `submit`: 키 하나 — `submitted`(제출 번호) · `empty`(참, 올릴 것 없음) · `too_big`(참, 함께 `bytes`·`commits`) ·
  `not_done`(사유, 개인 락 flock 을 못 잡았다).
- `submit_after`: 키 하나 — `fast_forwarded`(따라잡은 sha) · `kept`(그새 움직여 둔 개인 develop 의 sha) · `not_done`(사유).
  개인 락 종류의 「끝나지 않음」은 같은 일을 `not_before` 를 붙여 다시 넣는다(`work.requeue_later`, preflight F4).

확인 불가(`work.register_uncertain`, preflight F5): `gate` 는 같은 M 으로 새 게이트를 한 번 자동으로 넣고(Y13) 두 번째면
사람에게 넘긴다. `merge_land` 는 머지 실행기를 막는다. `merge_prepare` 는 준비 전으로 돌린다. `merge_after` 는 다시
돌리지 않고 알린다(팀 락은 쥐지 않는다). `submit_after` 는 곧바로 `cancelled` 로 푼다(해가 없다 — 개인 락을 놓는다).

모든 쓰기는 한 트랜잭션이다(`_tx`). 알림·수리 같은 바깥 일은 커밋 뒤에 부른다(`notify` 가 제 커밋을 친다).
"""
import contextlib
import datetime as dt
import json
import re
import sys
import time

import config
import defaults
import merge_worker
import notify
import people
import prompt_pieces
import repo_jobs
import repos
import tracker
import work

AUTO_KEY = "team_merge.auto"
HALT_PREFIX = "team_merge.halted."
# 지난 `merge_after` 가 덮은 착지의 끝 — 그 착지를 맡았던 `merge_land` 일 번호(내부 표시, 사람 설정이 아니다).
AFTER_CURSOR_PREFIX = "team_merge.after_upto."
TRIGGERS = ("schedule", "immediate", "manual", "repair")
# 인프라 실패 뒤 같은 M 의 새 게이트는 다음 tick(팀 모드 1분 검사, 하위 설계 4 의 7.4)에 나간다.
GATE_RETRY_SEC = 60
# 결과가 기록되기 전이면 「도는 팀 일」로 치는 종류 — 제출의 `work_id` 가 이 종류의 일을 가리킨다.
_IN_FLIGHT = ("merge_prepare", "merge_land")
# 재게이트 상한(5.5) — 이만큼 밀린 제출이 또 밀리면 착지 예약.
REGATE_MAX = 2
# `reserved` 값 — 예약을 쥠 / 예약 줄(예약이 풀리면 번호 순으로 받는다).
RESERVED = 1
RESERVE_WAIT = 2
# 게이트가 끝난 순서의 판정 기록(연달은 빨강, Y16) — 저장소마다 최근 몇 개(내부 표시, 사람 설정이 아니다).
GATE_LAST_PREFIX = "team_merge.gate_last."
_GATE_LAST_KEEP = 10


class Conflict(Exception):
    """(실행기, 저장소)에 열린 제출이 이미 있다 — HTTP 409. `submission` 은 그 열린 제출 번호."""
    code = 409

    def __init__(self, msg, submission=None):
        super().__init__(msg)
        self.submission = submission


def halt_key(repo):
    return HALT_PREFIX + repo


def _halted(conn, repo):
    return tracker.setting_get(conn, halt_key(repo), "") not in ("", "0")


def _now(offset_sec=0):
    # tracker._now() 와 같은 꼴 — 칸끼리의 문자열 비교가 곧 시각 비교다.
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() + offset_sec))


@contextlib.contextmanager
def _tx(conn):
    """읽고 판정하고 쓰는 것을 한 트랜잭션으로 — 두 보고가 같은 제출을 동시에 고치지 못한다(`BEGIN IMMEDIATE`).
    안에서는 커밋하지 않는 쓰기만 쓴다(`commit=False`). 예외면 되돌리고 다시 던진다. 들어올 때 앞서 열린 암묵
    트랜잭션은 커밋한다(`work.lease` 와 같은 꼴) — 부르는 쪽은 쓰다 만 것을 들고 오지 않는다."""
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.rollback()
        raise
    conn.commit()
    work.wake()


def _drop(what, row, sid, why):
    print(f"[team_queue] {what} 결과 버림(제출 #{sid}, 일 #{row.get('id')}): {why}", file=sys.stderr, flush=True)


# ── 알림(하위 설계 4 의 7.4) ─────────────────────────────────────────────────────

# 받는 사람 규칙 — 제출자 / 관리자 / 둘 다 / 그 저장소 사람(요청 이슈의 `notify.recipients`)과 관리자.
_SUBMITTER, _ADMINS, _BOTH, _REPO_PEOPLE = "submitter", "admins", "both", "repo_people"
# 사건 → (받는 사람, 알림 종류, 중요도, 제목 머리). 사람이 손을 대야 풀리는 것(정지·자격·확인 불가)은 요구 종류
# `blocked`, 머지 훅 실패는 `batch`(하위 설계 3 의 8.3), 나머지는 통지 `merge`(개인 큐 머지 알림과 같다).
# `submit_too_big`(제출 줄이 없다, 룰링 T8c)·`reservation_released`(예약 줄 풀림, 룰링 T13a)는 7.4 표 뒤에 더했다.
# `uncertain_cleared`(개인 큐 확인 불가 풀림, 룰링 T11a — 7.4 「개인 큐의 모든 알림 → 주인」)도 제출 줄이 없다: 받는 사람은
# 그 일의 실행기 주인(키워드 `executor`·`user`)이다. `land_uncertain` 은 7.4 의 「팀 큐 정지(확인 불가)」 줄이다 — 정지
# 설정은 바뀌지 않고 그 머지 실행기만 팀 일을 안 받으므로 제목을 「팀 큐 정지」와 가른다.
NOTIFY_EVENTS = {
    "submitted": (_SUBMITTER, "merge", 3, "제출 받음"),
    "landed": (_SUBMITTER, "merge", 3, "착지"),
    "failed_conflict": (_SUBMITTER, "merge", 4, "제출 실패(충돌)"),
    "failed_red": (_SUBMITTER, "merge", 4, "제출 실패(게이트 빨강)"),
    "regate": (_SUBMITTER, "merge", 3, "재게이트"),
    "reserved": (_SUBMITTER, "merge", 3, "착지 예약"),
    "repair_launched": (_SUBMITTER, "merge", 3, "수리 세션 발사"),
    "reservation_released": (_SUBMITTER, "merge", 4, "착지 예약 풀림"),
    "submit_too_big": (_SUBMITTER, "merge", 4, "제출 거절(50MB 넘음)"),
    "team_halted": (_ADMINS, "blocked", 4, "팀 큐 정지"),
    "land_uncertain": (_ADMINS, "blocked", 4, "착지 확인 불가 — 머지 실행기가 팀 일을 멈춤"),
    "merge_executor_offline_waiting": (_ADMINS, "blocked", 4, "머지 실행기 꺼짐 — 준비·착지 대기"),
    "push_auth": (_ADMINS, "blocked", 4, "착지 push 자격 거절"),
    "gate_uncertain_twice": (_BOTH, "blocked", 4, "게이트 두 번 확인 불가"),
    "uncertain_cleared": (_SUBMITTER, "merge", 3, "개인 큐 확인 불가 풀림"),
    "after_failed": (_REPO_PEOPLE, "batch", 4, "머지 훅 실패"),
}
_NOTIFY_BODY_MAX = 400


def _live_ids(conn):
    return {r["id"]: r for r in people.list_people(conn, include_disabled=False)}


def _admin_ids(conn):
    return [uid for uid, r in _live_ids(conn).items() if people.is_admin(r)]


def _submitter_id(conn, sub_row, kw):
    """제출자 — 제출 줄의 시킨 사람, 없으면(주기 제출) 그 실행기 주인. 제출 줄이 없는 사건(`submit_too_big`)은
    키워드 `user`·`executor` 로 같은 순서로 찾는다. 꺼졌거나 없으면 None."""
    if sub_row is not None:
        uid, eid = sub_row["requested_by"], sub_row["executor"]
    else:
        uid, eid = kw.get("user"), kw.get("executor")
    try:
        uid = int(uid) if uid not in (None, "") else None
    except (TypeError, ValueError):
        uid = None
    if uid is None and eid:
        r = conn.execute("SELECT user_id FROM executor WHERE id=?", (eid,)).fetchone()
        uid = r["user_id"] if r else None
    return uid if uid in _live_ids(conn) else None


def _notify_to(conn, rule, sub_row, kw):
    """받는 사람 id 목록(중복 없이, 순서 유지). 제출자가 꺼졌거나 없으면 관리자에게 간다(`notify.recipients` 와 같은
    내림)."""
    if rule == _ADMINS:
        return _admin_ids(conn)
    if rule == _REPO_PEOPLE:
        issues = kw.get("issues")
        if issues is None:
            issues = _issues_of_requests(conn, _request_ids(sub_row)) if sub_row is not None else []
        got = [uid for iid in issues for uid in notify.recipients(conn, iid)]
        return list(dict.fromkeys(got + _admin_ids(conn)))
    me = _submitter_id(conn, sub_row, kw)
    if rule == _SUBMITTER:
        return [me] if me is not None else _admin_ids(conn)
    return list(dict.fromkeys(([me] if me is not None else []) + _admin_ids(conn)))


def _notify_text(event, head, sub_row, kw):
    """(제목, 본문). 본문은 키워드 `text` 가 있으면 그것, 아니면 제출 줄의 `detail`, 그리고 사유·실패 작업."""
    repo = kw.get("repo") or (sub_row["repo"] if sub_row is not None else "")
    where = f"제출 #{sub_row['id']} ({repo})" if sub_row is not None else repo
    title = f"{head}: {where}" if where else head
    parts = [kw.get("text") or (sub_row["detail"] if sub_row is not None else "") or ""]
    if kw.get("why"):
        parts.append(f"사유: {kw['why']}")
    if kw.get("failed"):
        each = _NOTIFY_BODY_MAX // (2 * len(kw["failed"]))   # 작업마다 꼬리를 남긴다 — 실패 이유는 출력 끝(이슈 #2379)
        parts.append("; ".join(f"{name}: {repo_jobs.brief(detail, each)}" for name, detail in kw["failed"]))
    if kw.get("work"):
        parts.append(f"일 #{kw['work']}")
    if event == "landed" and sub_row is not None and sub_row["landed_sha"]:
        parts.append(f"origin/{sub_row['base']} {sub_row['landed_sha'][:12]}")
    return title, " · ".join(p for p in parts if p)[:_NOTIFY_BODY_MAX]


def _notify(conn, event, sub_row, **kw):
    """팀 큐 알림 한 건 — 하위 설계 4 의 7.4 표(`NOTIFY_EVENTS`)대로 받는 사람을 골라 `notify.emit_detail(…, to=…)`.
    사람별 발송처로만 나간다(결정 U5). 커밋 뒤에 부른다(`emit_detail` 이 그 접속에 제 커밋을 친다). 표 밖 사건과 발송
    실패는 남기고 삼킨다 — 알림이 착지 기록·재개를 막으면 안 된다."""
    spec = NOTIFY_EVENTS.get(event)
    if spec is None:
        print(f"[team_queue] 모르는 알림 사건 {event!r} — 보내지 않는다", file=sys.stderr, flush=True)
        return
    rule, kind, prio, head = spec
    try:
        to = _notify_to(conn, rule, sub_row, kw)
        title, body = _notify_text(event, head, sub_row, kw)
        notify.emit_detail(kind, title, body=body, url=f"{config.OPS_SVC_BASE}/merge", prio=prio,
                           tags=["twisted_rightwards_arrows"], conn=conn, to=to)
    except Exception as e:                                      # noqa: BLE001
        print(f"[team_queue] 알림 실패({event}, 제출 #{sub_row['id'] if sub_row is not None else '-'}):"
              f" {type(e).__name__}: {e}", file=sys.stderr, flush=True)


def _put_setting(conn, key, value):
    """커밋하지 않는 설정 쓰기 — `_tx` 안에서 쓴다(`tracker.setting_set` 은 제 커밋을 친다)."""
    conn.execute("INSERT INTO setting(key,value,updated) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET"
                 " value=excluded.value, updated=excluded.updated", (key, str(value), _now()))


def _gate_last(conn, repo):
    try:
        got = json.loads(tracker.setting_get(conn, GATE_LAST_PREFIX + repo, "[]") or "[]")
    except ValueError:
        return []
    return got if isinstance(got, list) else []


def _note_verdict(conn, sub, verdict):
    """게이트 판정(초록·빨강)을 끝난 순서대로 적는다 — 기록 몫의 트랜잭션 안에서 부른다."""
    last = _gate_last(conn, sub["repo"]) + [{"submission": sub["id"], "verdict": verdict}]
    _put_setting(conn, GATE_LAST_PREFIX + sub["repo"], json.dumps(last[-_GATE_LAST_KEEP:]))


def _check_red_streak(conn, sub_row):
    """연달은 빨강(Y16) — 게이트가 끝난 순서로 이 제출의 빨강 바로 앞 판정도 다른 제출의 빨강이면 그 저장소 팀 큐를
    정지하고(`team_merge.halted.<repo>=1`) 관리자에게 알린다. 빨강 기록 커밋 뒤에 부른다. 기록에서 이 제출의 자리를
    찾아 바로 앞을 보므로, 그 사이 다른 판정이 더 적혀도 결과가 같다."""
    repo = sub_row["repo"]
    halted = False
    with _tx(conn):
        last = _gate_last(conn, repo)
        at = max((i for i, v in enumerate(last) if v.get("submission") == sub_row["id"]), default=-1)
        prev = last[at - 1] if at >= 1 else {}
        if (at >= 1 and last[at].get("verdict") == "red" and prev.get("verdict") == "red"
                and prev.get("submission") != sub_row["id"] and not _halted(conn, repo)):
            _put_setting(conn, halt_key(repo), "1")
            halted = True
    if halted:
        print(f"[team_queue] 연달은 빨강 — {repo} 팀 큐 정지(제출 #{prev.get('submission')}·#{sub_row['id']})",
              file=sys.stderr, flush=True)
        _notify(conn, "team_halted", sub_row, why="red_streak", previous=prev.get("submission"))


def _run_after(fns, sub):
    """커밋 뒤의 바깥 일 — 하나가 실패해도 나머지는 돈다(알림 하나가 착지 기록·재개를 막으면 안 된다)."""
    for fn in fns:
        try:
            fn(sub)
        except Exception as e:                                  # noqa: BLE001
            print(f"[team_queue] 뒤 일 실패(제출 #{sub['id'] if sub else '?'}): {type(e).__name__}: {e}",
                  file=sys.stderr, flush=True)


# ── 제출 트리거(하위 설계 4 의 4.2·6.3) — 주기·즉시·손으로 ─────────────────────────────

# 사람 설정 `merge.submit_mode`(저장소 → 값 JSON, 결정 R6)의 값. 없거나 목록 밖이면 팀 기본 `merge.submit_mode_default`.
SUBMIT_MODES = ("schedule", "immediate", "manual")
# 마지막으로 낸 주기 제출의 시각 칸(그 시각, 내부 표시) — 같은 시각을 두 번 내지 않는다. 뒤에 `<실행기>.<저장소>`.
SUBMIT_LAST_PREFIX = "merge.submit_last."
# 시각이 지난 지 이만큼 안이면 낸다 — 1분 검사 한 tick 에 검사가 늦게 도는 여유 한 tick. 넘긴 시각(콘솔이 꺼져 있던
# 동안)은 몰아서 내지 않고 다음 시각을 기다린다.
SUBMIT_WINDOW_SEC = 120
# 끝나지 않은 일 — 이 상태의 `submit` 일이 그 (실행기, 저장소)에 있으면 새로 넣지 않는다.
_OPEN_WORK = ("queued", "leased", "started", "uncertain")
_DAY_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_HHMM_RE = re.compile(r"([0-9]{1,2}):([0-9]{2})")


def _day_index(name):
    try:
        return _DAY_NAMES.index(name)
    except ValueError:
        raise ValueError(f"요일 이름이 아니다: {name!r}") from None


def _parse_days(text):
    days = set()
    for item in text.lower().split(","):
        lo, sep, hi = item.partition("-")
        a = _day_index(lo)
        b = _day_index(hi) if sep else a
        days.update((a + i) % 7 for i in range((b - a) % 7 + 1))        # `fri-mon` 은 주말을 넘는다
    return days


def _parse_hhmm(text):
    m = _HHMM_RE.fullmatch(text)
    if not m or int(m[1]) > 23 or int(m[2]) > 59:
        raise ValueError(f"HH:MM 이 아니다: {text!r}")
    return dt.time(int(m[1]), int(m[2]))


def parse_schedule(text):
    """제출 시각 글 → `[(요일 집합, 시각)]`(요일 0=월). 꼴은 `mon-fri 07:30,12:00,18:00` — 요일(이름, 범위 `mon-fri`,
    쉼표 목록) 하나와 쉼표로 나눈 `HH:MM`. 묶음 여럿은 `;` 로 잇는다(`mon-fri 07:30; sat 10:00`). 요일만 본다 —
    공휴일은 거르지 않는다(공휴일엔 머지가 없어 묶음이 대개 비고, 빈 묶음은 제출을 만들지 않는다, 4.2). 꼴 밖이면
    ValueError. 팀 기본 시각의 저장 게이트(`defaults` 의 정규식)가 같은 꼴을 받는다."""
    out = []
    for part in (text or "").split(";"):
        bits = re.sub(r"\s*,\s*", ",", part.strip()).split()
        if len(bits) != 2:
            raise ValueError(f"「요일 시각,시각」 꼴이 아니다: {part.strip()!r}")
        days = _parse_days(bits[0])
        out += [(set(days), _parse_hhmm(t)) for t in bits[1].split(",")]
    return out


def _per_repo(raw, repo):
    """사람 설정 값(저장소 → 값 JSON)에서 그 저장소의 값 — 없거나 깨졌으면 빈 값."""
    try:
        got = json.loads(raw or "{}")
    except ValueError:
        return ""
    return str(got.get(repo) or "").strip() if isinstance(got, dict) else ""


def check_submit_pref(key, raw):
    """사람 설정 `merge.submit_mode`·`merge.submit_schedule` 의 저장 게이트(이슈 #1165 A11) — 정규화한 저장 글을
    돌려주고, 꼴 밖이면 ValueError. 값은 저장소 키 → 값의 JSON 객체다(결정 R6). 방법은 `SUBMIT_MODES` 중 하나,
    시각은 `parse_schedule` 이 읽는 글이어야 한다 — 아래 두 독자(`submit_mode`·`submit_schedule`)가 꼴 밖 값을 팀 기본으로
    조용히 접으므로, 틀린 값을 받아 두면 사람은 정했다고 믿는데 팀 기본이 돈다."""
    if key not in ("merge.submit_mode", "merge.submit_schedule"):
        raise ValueError(f"제출 설정 키가 아니다: {key!r}")
    try:
        got = json.loads(raw or "")
    except ValueError:
        raise ValueError(f"JSON 이 아니다: {raw!r} — 예: '{{\"edge\":\"schedule\"}}'") from None
    if not isinstance(got, dict) or not got:
        raise ValueError(f"저장소 키 → 값의 JSON 객체여야 한다: {raw!r}")
    for repo, v in got.items():
        if not repo.strip() or not isinstance(v, str):
            raise ValueError(f"저장소 키와 글 값이어야 한다: {repo!r} → {v!r}")
        if key == "merge.submit_mode" and v not in SUBMIT_MODES:
            raise ValueError(f"{repo}: 제출 방법은 {', '.join(SUBMIT_MODES)} 중 하나다: {v!r}")
        if key == "merge.submit_schedule":
            parse_schedule(v)               # 꼴 밖이면 ValueError — 그 사유가 그대로 나간다
    return json.dumps(got, ensure_ascii=False)


def _submit_owner(conn, executor_id):
    """제출 방법을 고르는 사람 — 그 실행기의 주인. 공용 실행기(`unattended`)는 사람이 없다(None) — 팀 기본을 따른다(10.1)."""
    ex = people.executor_get(conn, executor_id)
    return None if ex is None or ex["unattended"] else ex["user_id"]


def submit_mode(conn, executor_id, repo):
    """그 실행기·저장소의 제출 방법(`SUBMIT_MODES`) — 주인의 사람 설정 `merge.submit_mode`[repo], 없으면 팀 기본."""
    owner = _submit_owner(conn, executor_id)
    mode = _per_repo(people.pref_get(conn, "merge.submit_mode", owner, ""), repo) if owner is not None else ""
    return mode if mode in SUBMIT_MODES else defaults.get(conn, "merge.submit_mode_default")


def submit_schedule(conn, executor_id, repo):
    """그 실행기·저장소의 제출 시각(`parse_schedule` 꼴) — 주인의 사람 설정 `merge.submit_schedule`[repo], 없거나 꼴
    밖이면 팀 기본 `merge.submit_schedule_default`. 팀 기본도 못 읽으면 빈 목록(낼 시각이 없다)."""
    owner = _submit_owner(conn, executor_id)
    mine = _per_repo(people.pref_get(conn, "merge.submit_schedule", owner, ""), repo) if owner is not None else ""
    for text in (mine, defaults.get(conn, "merge.submit_schedule_default")):
        if not text:
            continue
        try:
            return parse_schedule(text)
        except ValueError as e:
            print(f"[team_queue] 제출 시각을 못 읽는다({executor_id}, {repo}): {e}", file=sys.stderr, flush=True)
    return []


def _as_dt(now):
    return now if isinstance(now, dt.datetime) else dt.datetime.fromisoformat(now)


def _due_slot(slots, at):
    """`at` 에서 `SUBMIT_WINDOW_SEC` 안으로 지난 가장 늦은 시각(`_now()` 꼴 글), 없으면 None. 자정 바로 뒤를 위해 어제도 본다."""
    best = None
    for day in (at.date(), at.date() - dt.timedelta(days=1)):
        for days, t in slots:
            slot = dt.datetime.combine(day, t)
            if day.weekday() in days and 0 <= (at - slot).total_seconds() < SUBMIT_WINDOW_SEC:
                best = max(best or slot, slot)
    return best.isoformat(timespec="seconds") if best else None


def next_submit_at(conn, executor_id, repo, now):
    """그 실행기·저장소의 다음 주기 제출 시각(`_now()` 꼴 글) — `now` 뒤 가장 이른 시각, 제출 방법이 `schedule` 이 아니거나
    낼 시각이 없으면 None. `/merge` 의 「다음 제출 12:00」 몫이다(화면만 읽는다 — 내는 것은 `due_submits`)."""
    if submit_mode(conn, executor_id, repo) != "schedule":
        return None
    at = _as_dt(now).replace(microsecond=0)
    best = None
    for days, t in submit_schedule(conn, executor_id, repo):
        for ahead in range(8):                       # 오늘부터 이레 — 요일 하나짜리 시각도 한 번은 돈다
            day = at.date() + dt.timedelta(days=ahead)
            slot = dt.datetime.combine(day, t)
            if day.weekday() in days and slot > at:
                best = min(best or slot, slot)
                break
    return best.isoformat(timespec="seconds") if best else None


def due_submits(conn, now):
    """시각이 된 주기 제출 → `[(실행기 id, 저장소)]`. 1분 검사(`executor_api.sweep`, 팀 모드)가 부르고, 부른 쪽이
    `trigger_submit(…, "schedule")` 로 넣는다. 대상은 폐기되지 않은 실행기에 체크아웃이 묶인 켜진 저장소이고 제출 방법이
    `schedule` 인 것이다. 그 시각을 `setting` `merge.submit_last.<실행기>.<저장소>` 에 적어 같은 시각을 두 번 내지 않는다
    — 그 시각에 열린 제출이 있어 넣지 못해도 그 시각은 지나간다(4.2 「건너뛴다」). 개인 모드는 빈 목록."""
    if not config.is_team():
        return []
    at = _as_dt(now)
    out = []
    for eid, repo in conn.execute(
            "SELECT er.executor_id, er.repo_key FROM executor_repo er JOIN executor e ON e.id = er.executor_id"
            " JOIN repo r ON r.key = er.repo_key JOIN user u ON u.id = e.user_id"
            " WHERE e.revoked_at='' AND u.disabled=0 AND r.enabled=1 AND er.local_path<>''"
            " ORDER BY er.executor_id, er.repo_key").fetchall():
        if submit_mode(conn, eid, repo) != "schedule":
            continue
        slot = _due_slot(submit_schedule(conn, eid, repo), at)
        key = f"{SUBMIT_LAST_PREFIX}{eid}.{repo}"
        if slot is None or tracker.setting_get(conn, key, "") >= slot:
            continue
        tracker.setting_set(conn, key, slot)
        out.append((eid, repo))
    return out


def _open_submit_work(conn, executor_id, repo):
    """그 (실행기, 저장소)의 끝나지 않은 `submit` 일 번호, 없으면 None."""
    for wid, payload in conn.execute(
            f"SELECT id, payload FROM work WHERE kind='submit' AND executor_id=? AND state IN"
            f" ({','.join('?' * len(_OPEN_WORK))}) ORDER BY id", (executor_id, *_OPEN_WORK)):
        try:
            if json.loads(payload).get("repo") == repo:
                return wid
        except (TypeError, ValueError, AttributeError):
            continue
    return None


def trigger_submit(conn, executor_id, repo, trigger):
    """그 실행기에 `submit` 일(페이로드 `repo`·`base`·`trigger`, 7.1)을 넣는다 → 일 번호. 그 (실행기, 저장소)에 열린
    제출이나 끝나지 않은 `submit` 일이 있으면 넣지 않고 None(4.2 — 열린 제출은 하나, 다음 시각은 건너뛴다). 묶음이
    비었는지는 실행기가 잰다(`empty` 면 제출 줄이 안 생긴다). 시킨 사람은 실행기 주인이다.

    모르는·꺼진 저장소, 그 실행기에 체크아웃이 안 묶였거나 폐기된 실행기는 `LookupError`, 모르는 계기는 ValueError.
    개인 모드는 None(제출이 없다)."""
    if trigger not in TRIGGERS:
        raise ValueError(f"제출 계기는 {'·'.join(TRIGGERS)} 중 하나여야 한다: {trigger!r}")
    if not config.is_team():
        return None
    repo_row = repos.get(conn, repo)
    if repo_row is None or not repo_row["enabled"]:
        raise LookupError(f"등록되지 않았거나 꺼진 저장소: {repo}")
    with _tx(conn):
        if tracker.sub_open(conn, executor_id, repo) is not None or _open_submit_work(conn, executor_id, repo):
            return None
        target = work.route(conn, "submit", executor=executor_id)      # 폐기된 실행기면 LookupError
        if not ((repos._er(conn, repo, target) or {}).get("local_path") or "").strip():
            raise LookupError(f"실행기 {target} 에 {repo} 체크아웃이 묶여 있지 않다(watchdog executor repo <경로>)")
        owner = people.executor_get(conn, target)["user_id"]
        return work.enqueue(conn, "submit", {"repo": repo, "base": repo_row["base"], "trigger": trigger},
                            executor_id=target, requested_by=str(owner), commit=False)


def submit_if_immediate(conn, executor_id, repo):
    """즉시 제출(6.3) — 제출 방법이 `immediate` 이면 `trigger_submit(…, "immediate")` → 일 번호, 아니면 None. 그 실행기의
    개인 큐 머지가 끝났을 때(`merge_worker.record_merge_local`)와, 열린 제출 동안 끝난 머지가 남은 채 그 제출이 착지했을
    때(`_land`) 부른다."""
    if submit_mode(conn, executor_id, repo) != "immediate":
        return None
    return trigger_submit(conn, executor_id, repo, "immediate")


def _submit_pending_after_landing(conn, sub):
    """착지 뒤 — 그 제출이 열린 동안 끝나 이번 묶음에 안 실린 머지가 있으면 다음 제출로 곧바로(즉시 제출인 사람만, 6.3).
    머지가 없으면 빈 `submit` 일을 넣지 않는다."""
    import merge_bundles      # 지연 import — merge_bundles 가 이 모듈을 지연 import 한다
    if merge_bundles.merged_unsubmitted(conn, sub["executor"], sub["repo"]):
        submit_if_immediate(conn, sub["executor"], sub["repo"])


def submit_now(conn, executor_id, repo):
    """「지금 제출」(`POST /merge/submit`, `watchdog submit`) → (HTTP 코드, 응답 사전). 권한은 부르는 라우트가 쟀다.
    200 `{"work"}` · 409 `{"error", "submission"}`(열린 제출) 또는 `{"error", "work"}`(이미 들어간 제출 일) ·
    400 저장소 없음 · 404 저장소·실행기·체크아웃을 못 찾음."""
    if not repo:
        return 400, {"error": "저장소(repo)가 없다 — watchdog submit <저장소>"}
    try:
        wid = trigger_submit(conn, executor_id, repo, "manual")
    except LookupError as e:
        return 404, {"error": str(e)}
    if wid is not None:
        return 200, {"work": wid, "executor": executor_id, "repo": repo}
    opened = tracker.sub_open(conn, executor_id, repo)
    if opened is not None:
        return 409, {"error": f"이미 열린 제출 #{opened['id']}", "submission": opened["id"]}
    queued = _open_submit_work(conn, executor_id, repo)
    return 409, {"error": f"이미 들어간 제출 일 #{queued}", "work": queued}


# ── 수리 세션(하위 설계 4 의 9.3, 결정 Y22) ──────────────────────────────────────────

# 수리 이슈의 출처 칸(`issue.source`, 유일) — 제출 하나에 수리 이슈 하나. 같은 제출의 둘째 부름은 그 이슈를 다시 쓴다.
REPAIR_SOURCE = "merge-submission:{sid}"


def _repair_issue(conn, sub):
    """그 제출의 수리 이슈 「제출 #S 수리」 번호 — 없으면 만든다(주인=제출자, 만든 사람=제출자). 못 만들면 None."""
    source = REPAIR_SOURCE.format(sid=sub["id"])
    r = conn.execute("SELECT id FROM issue_task WHERE source=?", (source,)).fetchone()
    if r is not None:
        return r[0]
    body = (f"팀 큐 제출 #{sub['id']}({sub['repo']}, `{sub['base']}`)이 실패했다 — {sub['detail'] or '사유 없음'}\n\n"
            "관제소가 제출자 실행기에 수리 세션을 띄운다(하위 설계 4 의 9.3).")
    with tracker.src_user_scope(sub["requested_by"]):
        iid = tracker.create(conn, f"제출 #{sub['id']} 수리", body=body, owner="me", size="S", source=source,
                             src=("batch", f"팀 큐 제출 #{sub['id']} 실패"))
    if iid is None:                                     # 동시에 다른 부름이 먼저 만들었다
        r = conn.execute("SELECT id FROM issue_task WHERE source=?", (source,)).fetchone()
        iid = r[0] if r is not None else None
    return iid


def submission_repair_prompt(sub, iid):
    """제출 수리 세션의 지시문 — 9.3 의 네 걸음. 고칠 자리가 피처 브랜치가 아니라 개인 `<base>` 묶음이라 개인 큐 수리
    (`merge_worker.repair_prompt`)와 다르다. 수리 브랜치는 개인 `<base>` 에서 따고 그 안에서 `origin/<base>` 를 머지한다
    (preflight F11 — 계획 원안의 `origin/<base>` 에서 따기는 개인 develop 의 묶음을 잃는다). 실패 내용은 콘솔이 지은 글이
    아니라 `protect` 로 감싼다(실행기의 자리표시 채우기가 건드리지 않게)."""
    n, base, repo = sub["id"], sub["base"], sub["repo"]
    detail = sub["detail"] or ""
    conflict = detail.startswith("충돌")
    what = "충돌" if conflict else "게이트 빨강"
    step2 = ("충돌을 풀어라." if conflict else
             "빨강의 원인을 고쳐라 — `origin/" + base + "` 자체가 빨강인지, 이 묶음과의 조합이 빨강인지 먼저 가려라.")
    return (
        f"관제소 팀 머지 큐가 제출 #{n}({repo}, 개인 `{base}` 의 묶음)을 `origin/{base}` 에 올리려다 {what}으로 "
        f"실패했다(이슈 #{iid}).\n\n"
        f"실패 내용:\n```\n{prompt_pieces.protect(detail[:1200])}\n```\n\n"
        f"**계약(반드시 지켜라)**: 개인 `{base}` 와 `origin` 에 직접 커밋·머지·push 하지 마라. 수리는 아래 수리 워크트리 "
        "안에서만 하고, 개인 큐와 팀 큐를 다시 거쳐서만 들어간다 — 직접 넣으면 게이트를 건너뛴다.\n\n"
        "할 일(네 걸음):\n"
        f"1. `git worktree add -b repair/s{n} .worktrees/repair-s{n} {base}` 로 개인 `{base}` 에서 수리 브랜치 "
        f"`repair/s{n}` 의 워크트리를 만들고 `cd .worktrees/repair-s{n}` 로 옮겨라.\n"
        f"2. `git fetch origin` 뒤 `git merge origin/{base}` 를 하고 {step2}\n"
        f"3. `{{wd_bin}}/merge-request {iid} repair/s{n} --green \"<무엇이 초록인지>\" --repo {repo}` 로 개인 큐에 "
        f"올려라. 개인 큐 게이트를 거쳐 개인 `{base}` 에 들어간다.\n"
        f"4. 개인 큐에서 머지된 뒤 `{{wd_bin}}/watchdog submit {repo}` 로 다시 제출해라.\n\n"
        "무엇이 원인이었고 무엇을 고쳤는지 이 이슈 로그에 한 줄 남겨라.")


def launch_submission_repair(conn, sid):
    """실패한 제출의 수리 세션(하위 설계 4 의 9.3) — 이슈 「제출 #S 수리」(주인=제출자)를 만들고 제출자 실행기로
    `launch` 일을 넣는다 → 일 번호, 넣지 않았으면 None. 커밋 뒤에 부른다(이슈를 만들고 제 커밋을 친다).

    cwd 는 제출자 실행기에 묶인 그 저장소 체크아웃 루트다(실행기 `check` 는 등록 저장소나 그 워크트리만 받는다) —
    수리 워크트리는 세션이 첫 걸음에서 만든다. 시킨 사람은 제출자, 발사 옵션은 그 실행기 기본(무인 아님). 같은
    제출(그 수리 이슈)에 도는 발사·산 세션이 있으면 `[머지 수리 보류]` 로그만 남긴다. 실행기나 체크아웃이 없으면
    `[머지 수리 미발사]` 로그만."""
    row = tracker.sub_get(conn, sid)
    if row is None:
        return None
    sub = dict(row)
    iid = _repair_issue(conn, sub)
    if iid is None:
        print(f"[team_queue] 수리 이슈를 못 만들었다(제출 #{sid})", file=sys.stderr, flush=True)
        return None
    eid = sub["executor"]
    cwd = ((repos._er(conn, sub["repo"], eid) or {}).get("local_path") or "").strip()
    if not cwd:
        tracker.add_log(conn, iid, f"[머지 수리 미발사] 제출 #{sid} — 제출자 실행기 {eid} 에 {sub['repo']} 체크아웃이"
                                   " 묶여 있지 않다(watchdog executor repo <경로>)")
        return None
    seq = f"i{iid}x{len(tracker.sessions_for(conn, iid)) + 1}"
    try:
        wid, why = merge_worker.enqueue_repair_launch(
            conn, issue_id=iid, executor=eid, cwd=cwd, prompt=submission_repair_prompt(sub, iid), seq=seq,
            display=f"repair-s{sid}", user=sub["requested_by"])
    except LookupError as e:
        tracker.add_log(conn, iid, f"[머지 수리 미발사] 제출 #{sid} — {e}")
        return None
    if wid is None:
        tracker.add_log(conn, iid, f"[머지 수리 보류] 제출 #{sid} — {why[:150]}")
        return None
    tracker.add_log(conn, iid, f"[머지 수리 발사] 제출 #{sid} — 실행기 {eid} 의 발사 일 #{wid}")
    _notify(conn, "repair_launched", row, work=wid, text=f"수리 이슈 #{iid} — 실행기 {eid} 의 발사 일 #{wid}")
    return wid


# ── 받기 ─────────────────────────────────────────────────────────────────────

def receive(conn, *, executor_id, user_id, repo, base, head_sha, src_origin_sha, commits, requests,
            trigger, bundle_name):
    """제출 bundle 을 받은 콘솔이 제출 줄을 만든다 → 새 번호. 열린 제출이 그 (실행기, 저장소)에 이미 있으면
    `Conflict`(409). 팀 설정 `team_merge.auto` 가 켜져 있으면 `approved`(준비 전), 아니면 `waiting`."""
    if trigger not in TRIGGERS:
        raise ValueError(f"제출 계기는 {'·'.join(TRIGGERS)} 중 하나여야 한다: {trigger!r}")
    with _tx(conn):
        opened = tracker.sub_open(conn, executor_id, repo)
        if opened is not None:
            raise Conflict(f"이미 열린 제출 #{opened['id']}", opened["id"])
        state = "approved" if defaults.get(conn, AUTO_KEY) else "waiting"
        sid = tracker.sub_insert(conn, repo=repo, base=base, requested_by=user_id, executor=executor_id,
                                 trigger=trigger, head_sha=head_sha, src_origin_sha=src_origin_sha,
                                 commits=commits, requests=requests, bundle=bundle_name, state=state,
                                 commit=False)
    return sid


# ── 다음 팀 일 고르기(하위 설계 4 의 7.2) ──────────────────────────────────────

def merge_executor_of(conn, repo_row):
    """저장소의 머지 실행기 — `repo.merge_executor`(폐기되지 않았으면), 없으면 공용 실행기(`unattended=1` 인
    첫 행). 둘 다 없으면 빈 값. 갈 곳(`work.route`)과 같은 함수를 쓴다(`work._merge_executor`)."""
    return work._merge_executor(conn, repo_row["key"])


def _open_subs(conn, keys):
    """그 저장소들의 승인된(`approved`·`running`) 제출 — 맡은 일의 종류(`work_kind`)를 붙여 번호 순으로."""
    ph = ",".join("?" * len(keys))
    return [dict(r) for r in conn.execute(
        "SELECT s.*, w.kind AS work_kind FROM merge_submission s LEFT JOIN work w ON w.id = s.work_id"
        f" WHERE s.repo IN ({ph}) AND s.state IN ('approved','running') ORDER BY s.id", keys)]


def _land_payload(s):
    return {"submission": s["id"], "repo": s["repo"], "base": s["base"], "m_sha": s["m_sha"],
            "head_sha": s["head_sha"], "src_origin_sha": s["src_origin_sha"],
            "regate_count": s["regate_count"], "reserved": s["reserved"] == RESERVED}


def _prepare_payload(s):
    return {"submission": s["id"], "repo": s["repo"], "base": s["base"], "head_sha": s["head_sha"],
            "src_origin_sha": s["src_origin_sha"]}


def _after_cursor(conn, repo):
    try:
        return int(tracker.setting_get(conn, AFTER_CURSOR_PREFIX + repo, "0") or 0)
    except ValueError:
        return 0


def _after_work(conn, repo_row, merge_executor_id):
    """③ — 지난 `merge_after` 뒤 착지가 있고 그 머지 실행기의 선언 사본에 `[[on.merge]]` 가 있으면 그 일. `tasks` 는
    켜진 머지 뒤 작업의 선언 키(`batch.merge_hook_jobs` 의 행 순서) — 실행기는 이것만 돈다(`batch.run_merge_hooks` 와
    같은 작업·순서, 명령 글자가 아니다)."""
    key = repo_row["key"]
    landed = [r[0] for r in conn.execute(
        "SELECT id FROM merge_submission WHERE repo=? AND state='landed' AND COALESCE(work_id,0)>?"
        " ORDER BY work_id, id", (key, _after_cursor(conn, key)))]
    if not landed:
        return None
    m = repos.manifest(conn, key, merge_executor_id)
    if not m or not (m.get("on") or {}).get("merge"):
        return None
    import batch      # 지연 import — batch 는 무겁고 team_queue 를 모른다
    tasks = [repo_jobs.task_key_of(key, j["key"]) for j in batch.merge_hook_jobs(conn, key)]
    return "merge_after", {"repo": key, "base": repo_row["base"], "landed": landed, "tasks": tasks}


def _land_uncertain(conn, merge_executor_id):
    return conn.execute("SELECT 1 FROM work WHERE executor_id=? AND kind='merge_land' AND state='uncertain' LIMIT 1",
                        (merge_executor_id,)).fetchone() is not None


def next_team_work(conn, merge_executor_id):
    """머지 실행기가 비었을 때 낼 팀 일 `(kind, payload)` 또는 None. 순서(하위 설계 4 의 7.2):

    ① 착지 대기 제출 가운데 `gated_at` 이 가장 이른 것의 `merge_land`. 저장소에 착지 예약(`reserved`)이 걸려
       있으면 그 저장소는 예약된 제출만(예약 게이트가 끝날 때까지 남의 착지를 안 낸다).
    ② 없으면 준비 전 제출 가운데 가장 오래된(번호가 낮은) 것의 `merge_prepare`.
    ③ 둘 다 없고 지난 `merge_after` 뒤 착지가 있으면 `merge_after`(선언에 `[[on.merge]]` 가 있을 때만).
    ④ 팀 큐가 정지된 저장소(`team_merge.halted.<repo>`)는 준비·착지를 건너뛴다. 보류(`held_by`)는 ①② 에서 뺀다.
    ⑤ 이 실행기에 확인 불가인 `merge_land` 가 있으면 아무것도 내지 않는다(7.3 — 장부를 기다린다).

    이 실행기가 머지 실행기인 저장소만 본다. 읽기만 한다 — 고른 일을 넣은 쪽이 같은 트랜잭션에서 `note_issued` 를
    부른다. 내준 뒤 결과가 기록되기 전인 제출(`work_id` 가 `merge_prepare`·`merge_land` 일)은 다시 고르지 않고,
    그런 제출이 있는 저장소에는 ③ 도 내지 않는다(착지 기록 전에 `merge_after` 의 착지 목록을 닫지 않는다)."""
    served = [r for r in repos.rows(conn, enabled_only=True) if merge_executor_of(conn, r) == merge_executor_id]
    if not merge_executor_id or not served or _land_uncertain(conn, merge_executor_id):
        return None
    subs = _open_subs(conn, [r["key"] for r in served])
    lands, prepares = [], []
    for r in served:
        if _halted(conn, r["key"]):
            continue
        mine = [s for s in subs if s["repo"] == r["key"]]
        pool = [s for s in mine if s["state"] == "running" and s["reserved"] == RESERVED] or mine
        lands += [s for s in pool if s["state"] == "running" and s["gated_at"] and s["held_by"] is None
                  and s["work_kind"] not in _IN_FLIGHT]
        prepares += [s for s in mine if s["state"] == "approved" and not s["m_sha"] and s["held_by"] is None
                     and s["work_kind"] not in _IN_FLIGHT]
    if lands:
        return "merge_land", _land_payload(min(lands, key=lambda s: (s["gated_at"], s["id"])))
    if prepares:
        return "merge_prepare", _prepare_payload(prepares[0])
    for r in served:
        if any(s["repo"] == r["key"] and s["work_kind"] in _IN_FLIGHT for s in subs):
            continue
        picked = _after_work(conn, r, merge_executor_id)
        if picked:
            return picked
    return None


def merge_executor_waiting(conn, merge_executor_id):
    """그 머지 실행기를 기다리는 팀 일이 있는 저장소 키 목록(정렬) — 꺼진 머지 실행기 알림(`executor_api.sweep`)이 쓴다.
    읽기만 한다. 기다림은 셋이다: ① 그 실행기가 머지 실행기인 저장소에 준비 전·착지 대기 제출(보류 아님, 팀 큐 정지면
    빼고)이나 내준 뒤 결과가 안 온 준비·착지가 있다 ② 그 저장소에 지난 `merge_after` 뒤 착지가 있다(`_after_work`)
    ③ 그 실행기 앞으로 `queued`·`leased`·`started` 인 팀 락 일이 있다."""
    if not merge_executor_id:
        return []
    served = [r for r in repos.rows(conn, enabled_only=True) if merge_executor_of(conn, r) == merge_executor_id]
    subs = _open_subs(conn, [r["key"] for r in served]) if served else []
    found = set()
    for r in served:
        halted = _halted(conn, r["key"])
        for s in (s for s in subs if s["repo"] == r["key"]):
            stage = s["held_by"] is None and not halted and (
                (s["state"] == "approved" and not s["m_sha"]) or (s["state"] == "running" and s["gated_at"]))
            if stage or s["work_kind"] in _IN_FLIGHT:
                found.add(r["key"])
        if r["key"] not in found and _after_work(conn, r, merge_executor_id):
            found.add(r["key"])
    ph = ",".join("?" * len(work.TEAM_LOCK_KINDS))
    for (payload,) in conn.execute(f"SELECT payload FROM work WHERE executor_id=? AND kind IN ({ph})"
                                   " AND state IN ('queued','leased','started')",
                                   (merge_executor_id, *work.TEAM_LOCK_KINDS)):
        try:
            repo = (json.loads(payload or "{}") or {}).get("repo")
        except (TypeError, ValueError, AttributeError):
            repo = None
        if repo:
            found.add(repo)
    return sorted(found)


def note_issued(conn, kind, payload, work_id):
    """`next_team_work` 가 고른 일을 넣었다는 표시 — 넣은 쪽의 트랜잭션 안에서 부른다(여기서 커밋하지 않는다).
    `merge_prepare`·`merge_land` 는 제출의 `work_id` 를 그 일로, `merge_after` 는 그 저장소의 착지 표시를
    실린 착지 가운데 가장 늦은 `merge_land` 일 번호로 옮긴다."""
    if kind in _IN_FLIGHT:
        tracker.sub_set(conn, payload["submission"], work_id=work_id, commit=False)
    elif kind == "merge_after" and payload.get("landed"):
        landed = list(payload["landed"])
        ph = ",".join("?" * len(landed))
        (top,) = conn.execute(f"SELECT MAX(work_id) FROM merge_submission WHERE id IN ({ph})", landed).fetchone()
        upto = max(_after_cursor(conn, payload["repo"]), top or 0)
        _put_setting(conn, AFTER_CURSOR_PREFIX + payload["repo"], upto)


# ── 기록 몫(콘솔 쪽, 결과가 닿을 때 한 번) ──────────────────────────────────────

def _submit_spec(conn, repo, executor_id):
    """그 실행기의 선언 사본에서 읽은 제출 게이트 `{"cmd","cwd","marks","timeout"}` — 사본이 없으면 None."""
    m = repos.manifest(conn, repo, executor_id)
    return repos.submit_of(m) if m else None


def _reason(state, result):
    return str(result.get("reason") or result.get("error") or f"{state} 로 끝났다")[:300]


def _deadline(conn, sub):
    spec = _submit_spec(conn, sub["repo"], sub["executor"])
    return spec["timeout"] if spec else repos.SUBMIT_TIMEOUT_DEFAULT


def _release_reservation(conn, sub):
    """제출이 쥔 예약(또는 예약 줄 자리)을 놓는다 — 트랜잭션 안에서. 쥔 예약을 놓았으면 그 저장소 예약 줄의 첫
    제출(번호 순, 보류 아님)에 예약을 넘기고 그 번호를 돌려준다(알림은 부른 쪽이 커밋 뒤에). 넘겨받는 제출은 게이트가
    살아 있어야 한다 — 초록이 이미 닿았거나 맡은 일이 실행기에 나가 있다(`leased`·`started`). 줄에 있거나(`queued`)
    확인 불가인 게이트의 제출이 받으면, 꺼진 제출자 PC 하나가 그 저장소 팀 착지를 세운다(5.5, Y18). 못 받은 제출은
    줄에 남아 다음에 풀릴 때 다시 본다."""
    if not sub["reserved"]:
        return None
    tracker.sub_set(conn, sub["id"], reserved=0, commit=False)
    if sub["reserved"] != RESERVED:
        return None
    nxt = conn.execute(
        "SELECT s.id FROM merge_submission s LEFT JOIN work w ON w.id = s.work_id"
        " WHERE s.repo=? AND s.state='running' AND s.reserved=? AND s.held_by IS NULL AND s.id<>?"
        " AND (s.gated_at IS NOT NULL OR w.state IN ('leased','started')) ORDER BY s.id LIMIT 1",
        (sub["repo"], RESERVE_WAIT, sub["id"])).fetchone()
    if nxt is None:
        return None
    tracker.sub_set(conn, nxt[0], reserved=RESERVED, detail="착지 예약 — 앞 예약이 풀려 받았다", commit=False)
    return nxt[0]


def _promoted(conn, nid):
    """예약을 넘겨받은 제출의 알림 — 커밋 뒤에 부를 함수 목록(없으면 빈 목록)."""
    return [lambda _s: _notify(conn, "reserved", tracker.sub_get(conn, nid))] if nid else []


# 팀 게이트 `started` 임대의 여유 — 임대는 게이트 기한 + 이만큼(7.3, 실행기 쪽 `executor.TEAM_LEASE_PAD_SEC` 와 같다).
GATE_LEASE_PAD_SEC = 600


def release_stale_reservations(conn, now=None):
    """착지 예약을 쥔 제출의 게이트가 제출자 실행기에 안 나간 채(`queued`) 팀 게이트 임대(기한 + 600초,
    기본 기한이면 5400+600=6000초)보다 오래 서 있으면 예약을 푼다(룰링 T5d). 꺼진 제출자 PC 는 게이트를 가져가지 않아 확인 불가도
    되지 않으므로, 이것이 없으면 예약이 영영 안 풀려 그 저장소 팀 착지가 선다(5.5, Y18). 게이트 일은 그대로 둔다 —
    PC 가 돌아오면 돈다. 예약 줄의 다음 제출이 예약을 받고(`_release_reservation`), 제출자에게 알린다
    (`reservation_released`). 1분 검사(`executor_api.sweep`, 팀 모드)가 부른다. 푼 제출 번호 목록."""
    at = _as_dt(now or _now())
    out = []
    rows = conn.execute(
        "SELECT s.id, w.id, w.created, w.payload FROM merge_submission s JOIN work w ON w.id = s.work_id"
        " WHERE s.state='running' AND s.reserved=? AND w.kind='gate' AND w.state='queued' ORDER BY s.id",
        (RESERVED,)).fetchall()
    for sid, wid, created, payload in rows:
        try:
            deadline = int((json.loads(payload) or {}).get("deadline") or 0)
        except (TypeError, ValueError, AttributeError):
            deadline = 0
        lease = (deadline if deadline > 0 else repos.SUBMIT_TIMEOUT_DEFAULT) + GATE_LEASE_PAD_SEC
        if (at - dt.datetime.fromisoformat(created)).total_seconds() <= lease:
            continue
        after = []
        with _tx(conn):
            sub = tracker.sub_get(conn, sid)
            if sub is None or sub["state"] != "running" or sub["reserved"] != RESERVED or sub["work_id"] != wid:
                continue
            after += _promoted(conn, _release_reservation(conn, sub))
            tracker.sub_set(conn, sid, detail=f"착지 예약 풀림 — 제출자 실행기가 게이트를 {lease}초 넘게 안 가져갔다",
                            commit=False)
            after.append(lambda s, w=wid: _notify(conn, "reservation_released", s, why="gate_queued", work=w))
        _run_after(after, tracker.sub_get(conn, sid))
        out.append(sid)
    return out


def _enqueue_gate(conn, sub, m_sha, deadline, *, not_before=None):
    payload = {"submission": sub["id"], "repo": sub["repo"], "base": sub["base"], "m_sha": m_sha,
               "deadline": deadline}
    who = "" if sub["requested_by"] is None else str(sub["requested_by"])
    return work.enqueue(conn, "gate", payload, executor_id=sub["executor"], requested_by=who,
                        not_before=not_before, commit=False)


def record_prepare(conn, row, state, result):
    """`merge_prepare` 결과. `prepared` → `m_sha` 를 적고 제출자 실행기에 `gate`(기한 = 선언의 제출 게이트
    timeout). `conflict` → `failed`(충돌 파일 목록을 detail), 알림·수리. 「끝나지 않음」 → 준비 전으로(실패 아님).
    실행기가 일을 실패로 끝냈으면 `failed`. 이미 준비가 끝났거나 끝난 제출이면 버린다."""
    sid = (row.get("payload") or {}).get("submission")
    after = []
    with _tx(conn):
        sub = tracker.sub_get(conn, sid)
        if sub is None or sub["state"] != "approved" or sub["m_sha"] or sub["work_id"] not in (None, row["id"]):
            _drop("준비", row, sid, "준비 전 제출이 아니거나 다른 준비가 맡았다")
            return
        if state != "done":
            tracker.sub_set(conn, sid, state="failed", work_id=None, detail=f"준비 실패: {_reason(state, result)}",
                            commit=False)
        elif result.get("not_done"):
            tracker.sub_set(conn, sid, work_id=None, commit=False)
            print(f"[team_queue] 준비 끝나지 않음 — 준비 전으로(제출 #{sid}): {result['not_done']}",
                  file=sys.stderr, flush=True)
        elif "conflict" in result:
            files = [str(f) for f in (result.get("conflict") or [])]
            tracker.sub_set(conn, sid, state="failed", work_id=None,
                            detail="충돌: " + (", ".join(files) or "파일 목록 없음"), commit=False)
            after = [lambda s: _notify(conn, "failed_conflict", s), lambda s: launch_submission_repair(conn, sid)]
        elif result.get("prepared") and result.get("m_sha"):
            m_sha = str(result["m_sha"])
            gid = _enqueue_gate(conn, sub, m_sha, _deadline(conn, sub))
            tracker.sub_set(conn, sid, state="running", m_sha=m_sha, gated_at=None, gate_work=None, detail="",
                            work_id=gid, commit=False)
        else:
            tracker.sub_set(conn, sid, state="failed", work_id=None,
                            detail=f"준비 결과를 모른다: {json.dumps(result, ensure_ascii=False)[:200]}", commit=False)
    _run_after(after, tracker.sub_get(conn, sid))


def _last_line(text):
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    return lines[-1][:200] if lines else ""


def _gate_spec(conn, sub, result):
    """게이트가 실제로 돈 선언의 제출 게이트 → `(spec, 사유)`. 실행기는 게이트 직전에 `origin/<base>` 커밋본 선언을
    읽어 결과 `manifest`(`sha`·`text`)에 싣는다 — 콘솔은 그 원문을 지금 규칙(`validate_manifest`)으로 다시 재서 쓰고,
    제출자 실행기의 선언 사본과 다르면 그 원문으로 갈아 끼운다(다음 게이트 기한·`_after_work` 도 같은 선언을 본다).
    묶을 때 찍은 사본만 쓰면 그 뒤 `[submit]` 이 생기거나 바뀐 저장소에서 콘솔이 옛 표식으로 초록을 빨강으로 뒤집고
    기한을 1200초로 줄인다. 원문을 받는 것은 새 신뢰가 아니다 — 게이트 출력도, 사본을 적는 `bind_repo` 도 그 실행기
    손에 있다(Y15). 원문이 지금 규칙에 맞지 않으면 `(None, 사유)`(→ 인프라, 빨강 아님). `manifest` 가 없는 결과(앞 판
    실행기)는 사본으로 잰다."""
    got = result.get("manifest")
    if got is None:
        spec = _submit_spec(conn, sub["repo"], sub["executor"])
        return spec, ("" if spec else "제출자 실행기의 선언 사본이 없어 표식을 잴 수 없다")
    sha, text = (got.get("sha"), got.get("text")) if isinstance(got, dict) else (None, None)
    if not isinstance(sha, str) or not sha or not isinstance(text, str):
        return None, "게이트 결과의 선언(manifest)이 sha·text 꼴이 아니다"
    m, why = repos.validate_manifest(text, base=sub["base"])
    if m is None:
        return None, f"게이트가 돈 선언(origin/{sub['base']} {sha[:12]})이 지금 규칙에 맞지 않는다: {why}"[:300]
    er = conn.execute("SELECT manifest_sha, manifest_text FROM executor_repo WHERE executor_id=? AND repo_key=?",
                      (sub["executor"], sub["repo"])).fetchone()
    if er is not None and (er[0] != sha or er[1] != text):
        try:
            repos.store_probe(conn, sub["executor"], sub["repo"], {"sha": sha, "text": text}, commit=False)
        except ValueError as e:                     # 그새 등록이 지워졌다 — 판정은 받은 원문으로 한다
            print(f"[team_queue] 선언 사본을 못 갈았다(제출 #{sub['id']}): {e}", file=sys.stderr, flush=True)
    return repos.submit_of(m), ""


def _judge(conn, sub, state, result):
    """게이트 결과 → (`green`·`red`·`infra`, 한 줄). 보고된 초록도 sha 가 `m_sha` 와 같고 게이트가 돈 선언의 `marks`
    가 출력 꼬리에 모두 있어야 초록이다(5.7 — 판정 규칙은 `merge_worker.gate_verdict` 그대로). 선언은 `_gate_spec`
    (실행기가 실은 원문, 없으면 사본). 실행기가 일을 실패·거절로 끝냈거나 표식을 잴 선언이 없으면 인프라 실패로 친다
    (판정을 못 낸 것이지 빨강이 아니다)."""
    if state != "done":
        return "infra", f"게이트 일이 끝나지 못했다: {_reason(state, result)}"
    spec, why = _gate_spec(conn, sub, result)
    verdict = result.get("verdict")
    tail = str(result.get("tail") or "")
    if verdict == "infra":
        return "infra", _last_line(tail) or "게이트 인프라 실패"
    if verdict != "green":
        return "red", "게이트 빨강" + (f": {_last_line(tail)}" if _last_line(tail) else "")
    sha = str(result.get("sha") or "")
    if sha != sub["m_sha"]:
        return "red", f"보고한 sha({sha[:12] or '없음'})가 M({sub['m_sha'][:12]})과 다르다"
    if spec is None:
        return "infra", why
    ok, summary = merge_worker.gate_verdict({"gate_marks": spec["marks"]}, tail, 0)
    return ("green" if ok else "red"), summary


def record_gate(conn, row, state, result):
    """`gate` 결과. 같은 M 에 대해 먼저 닿은 판정(초록·빨강) 하나만 쓴다 — 옛 일의 늦은 결과와 바뀐 M 의 결과는
    버리고 stderr 한 줄. 초록 → `gated_at=지금`(착지 대기). 빨강 → `failed`, 연달은 빨강 검사·알림·수리.
    인프라 실패 → 개인 큐 보류 규칙대로(`merge_worker.HOLD_LIMIT` 번째면 경합 `failed`) 다음 tick 에 같은 M 으로
    새 `gate`. 인프라 실패는 지금 맡은 게이트의 것만 센다. 실패로 끝나면 쥔 예약을 놓는다(5.5). 초록·빨강은 끝난
    순서대로 적는다(연달은 빨강 검사가 읽는다)."""
    p = row.get("payload") or {}
    sid, m_sha = p.get("submission"), p.get("m_sha")
    after = []
    with _tx(conn):
        sub = tracker.sub_get(conn, sid)
        if sub is None or sub["state"] != "running" or not sub["m_sha"] or m_sha != sub["m_sha"]:
            _drop("게이트", row, sid, "끝났거나 M 이 바뀐 제출")
            return
        try:
            first = json.loads(sub["gate_work"] or "{}")
        except ValueError:
            first = {}
        if first.get("m_sha") == m_sha:
            _drop("게이트", row, sid, f"같은 M 의 먼저 닿은 결과(일 #{first.get('work')})가 있다")
            return
        verdict, line = _judge(conn, sub, state, result)
        if verdict == "infra":
            if sub["work_id"] not in (None, row["id"]):
                _drop("게이트", row, sid, f"지금 맡은 게이트(일 #{sub['work_id']})가 아니다")
                return
            k, reason, _prev = merge_worker._next_hold(sub["detail"], "보류: " + line)
            if k >= merge_worker.HOLD_LIMIT:
                after = _promoted(conn, _release_reservation(conn, sub))
                tracker.sub_set(conn, sid, state="failed", work_id=None,
                                detail=f"{merge_worker._HOLDS_PREFIX} — {reason}", commit=False)
            else:
                deadline = _deadline(conn, sub)
                gid = _enqueue_gate(conn, sub, m_sha, deadline, not_before=_now(GATE_RETRY_SEC))
                tracker.sub_set(conn, sid, work_id=gid, detail=f"보류({k}/{merge_worker.HOLD_LIMIT}): {reason}",
                                commit=False)
        else:
            mark = json.dumps({"work": row["id"], "m_sha": m_sha, "verdict": verdict}, separators=(", ", ": "))
            _note_verdict(conn, sub, verdict)
            if verdict == "green":
                tracker.sub_set(conn, sid, gated_at=_now(), work_id=None, gate_work=mark, detail=line, commit=False)
            else:
                promoted = _release_reservation(conn, sub)
                tracker.sub_set(conn, sid, state="failed", work_id=None, gate_work=mark, detail=line, commit=False)
                after = [lambda s: _check_red_streak(conn, s), lambda s: _notify(conn, "failed_red", s),
                         lambda s: launch_submission_repair(conn, sid), *_promoted(conn, promoted)]
    _run_after(after, tracker.sub_get(conn, sid))


def _request_ids(sub):
    try:
        got = json.loads(sub["requests"] or "[]")
    except ValueError:
        return []
    return [int(x) for x in got if isinstance(x, int) or (isinstance(x, str) and x.isdigit())]


def _issues_of_requests(conn, ids):
    """개인 큐 요청 번호들 → 그 이슈 번호(등장 순, 중복 없이)."""
    if not ids:
        return []
    ph = ",".join("?" * len(ids))
    return list(dict.fromkeys(r[0] for r in conn.execute(
        f"SELECT issue_id FROM merge_request WHERE id IN ({ph}) ORDER BY id", ids)))


def _log_issues(conn, issues, text):
    for iid in issues:
        tracker.add_log(conn, iid, text)


def _resume_push(sha, repo):
    import batch      # 지연 import — batch 는 무겁고 team_queue 를 모른다
    batch.resume_on_push(tip=sha, repo=repo)


def _land(conn, row, sub, sha, *, late):
    """착지 — 트랜잭션 안의 쓰기와, 커밋 뒤에 부를 일 목록. `work_id` 는 그 `merge_land` 일로 남긴다(T4b —
    `merge_after` 가 이 번호로 착지를 고른다)."""
    sid = sub["id"]
    promoted = _release_reservation(conn, sub)
    tag = "착지(늦은 확인)" if late else "push"
    tracker.sub_set(conn, sid, state="landed", landed_sha=sha, work_id=row["id"], uncertain=None,
                    detail=f"[{tag}] origin/{sub['base']} 에 올라감({sha[:12]})", commit=False)
    ids = _request_ids(sub)
    if ids:
        conn.execute(f"UPDATE merge_request SET submission=? WHERE id IN ({','.join('?' * len(ids))})", (sid, *ids))
    issues = _issues_of_requests(conn, ids)
    who = "" if sub["requested_by"] is None else str(sub["requested_by"])
    work.enqueue(conn, "submit_after", {"submission": sid, "repo": sub["repo"], "base": sub["base"],
                                        "head_sha": sub["head_sha"], "landed_sha": sha},
                 executor_id=sub["executor"], requested_by=who, commit=False)
    line = f"[{tag}] 제출 #{sid} 로 origin/{sub['base']} 에 올라감({sha})"
    return [lambda _s: _log_issues(conn, issues, line), lambda _s: _resume_push(sha, sub["repo"]),
            lambda s: _notify(conn, "landed", s, late=late), *_promoted(conn, promoted),
            lambda s: _submit_pending_after_landing(conn, s)]


def _regate(conn, sub, new_m):
    """착지 때 base 가 움직였다 — 새 M 으로 같은 제출자 실행기에 게이트(5.4). 이미 `REGATE_MAX` 번 밀렸으면 착지
    예약(5.5): 그 저장소에 예약이 없으면 쥐고, 있으면 예약 줄에 선다. 쥔 예약은 재게이트해도 그대로다."""
    sid, count, reserved = sub["id"], sub["regate_count"], sub["reserved"]
    if count < REGATE_MAX:
        count += 1
        event, detail = "regate", f"재게이트 {count}/{REGATE_MAX} — origin/{sub['base']} 가 움직였다"
    elif reserved == RESERVED:
        event, detail = "regate", "착지 예약 — 예약을 쥔 채 한 번 더 재게이트"
    else:
        taken = conn.execute("SELECT 1 FROM merge_submission WHERE repo=? AND state='running' AND reserved=?"
                             " AND id<>?", (sub["repo"], RESERVED, sid)).fetchone()
        if taken:
            reserved, event, detail = RESERVE_WAIT, "regate", "착지 예약 줄 — 앞 예약이 풀리면 받는다"
        else:
            reserved, event, detail = RESERVED, "reserved", "착지 예약 — 이 게이트가 끝날 때까지 남의 착지를 안 낸다"
    gid = _enqueue_gate(conn, sub, new_m, _deadline(conn, sub))
    tracker.sub_set(conn, sid, m_sha=new_m, regate_count=count, reserved=reserved, gated_at=None, gate_work=None,
                    work_id=gid, uncertain=None, detail=detail, commit=False)
    return [lambda s: _notify(conn, event, s)]


def record_land(conn, row, state, result):
    """`merge_land` 결과(7.1). `landed` → 착지(제출 `landed`, 묶음 요청의 `merge_request.submission`, 요청 이슈 로그
    `[push] 제출 #S 로 origin/<base> 에 올라감(<sha>)`, `wait:push` 재개, 제출자 실행기에 `submit_after`). `regate` →
    새 M 으로 게이트(세 번째면 착지 예약). `conflict` → `failed`·예약 풀기·알림·수리. 「끝나지 않음」 → 착지 대기로.
    `failed` 는 제출 실패(push 자격 거절이면 관리자 알림). 확인 불가 풀기로 `failed` 가 된 제출에 실제 push 가 늦게 오면
    `landed` 로 고치고 `[착지(늦은 확인)]` 를 남긴다. 그 제출을 맡은 착지 일이 아니면 버린다.

    bundle 정리는 따로 표시하지 않는다 — 끝난 상태(`landed`·`failed`·`canceled`)와 `updated` 가 곧 「7일 뒤 지움」의
    기준이다(4.3, bundle 자리를 맡는 쪽이 읽는다). 머지 실행기의 팀 ref 는 실행기가 지운다(`team_merge_exec.prune_team_refs`
    — 열린 제출 목록 `merge_bundles.OPEN_API` 로 가른다)."""
    sid = (row.get("payload") or {}).get("submission")
    after = []
    with _tx(conn):
        sub = tracker.sub_get(conn, sid)
        landed = str(result.get("landed") or "") if state == "done" and isinstance(result.get("landed"), str) else ""
        if sub is None or sub["work_id"] != row["id"] or not (
                sub["state"] == "running" or (sub["state"] == "failed" and landed)):
            _drop("착지", row, sid, "착지 대기 제출이 아니거나 다른 착지가 맡았다")
            return
        if landed:
            after = _land(conn, row, sub, landed, late=sub["state"] == "failed")
        elif state != "done":
            promoted = _release_reservation(conn, sub)
            if result.get("class") == "push-auth":
                tracker.sub_set(conn, sid, state="failed", work_id=None, uncertain=None,
                                detail=f"push 자격 거절: {_reason(state, result)}", commit=False)
                after = [lambda s: _notify(conn, "push_auth", s)]
            else:
                tracker.sub_set(conn, sid, state="failed", work_id=None, uncertain=None,
                                detail=f"착지 실패: {_reason(state, result)}", commit=False)
            after += _promoted(conn, promoted)
        elif result.get("not_done"):
            tracker.sub_set(conn, sid, work_id=None, uncertain=None, commit=False)
            print(f"[team_queue] 착지 끝나지 않음 — 착지 대기로(제출 #{sid}): {result['not_done']}",
                  file=sys.stderr, flush=True)
        elif "conflict" in result:
            promoted = _release_reservation(conn, sub)
            files = [str(f) for f in (result.get("conflict") or [])]
            tracker.sub_set(conn, sid, state="failed", work_id=None, uncertain=None,
                            detail="충돌(착지): " + (", ".join(files) or "파일 목록 없음"), commit=False)
            after = [lambda s: _notify(conn, "failed_conflict", s), lambda s: launch_submission_repair(conn, sid),
                     *_promoted(conn, promoted)]
        elif isinstance(result.get("regate"), str) and result["regate"]:
            after = _regate(conn, sub, result["regate"])
        else:
            promoted = _release_reservation(conn, sub)
            tracker.sub_set(conn, sid, state="failed", work_id=None, uncertain=None,
                            detail=f"착지 결과를 모른다: {json.dumps(result, ensure_ascii=False)[:200]}", commit=False)
            after = _promoted(conn, promoted)
    _run_after(after, tracker.sub_get(conn, sid))


def _after_not_done(conn, repo, landed, why):
    """「끝나지 않음」인 `merge_after`(팀 락 flock 을 못 잡았다, preflight F4) — 아무 작업도 안 돌았다. 내줄 때 옮긴 착지
    표시(`note_issued`)를 그 착지들 앞으로 되돌려, 기다림(`work._team_cooling`) 뒤 다음 `lease` 가 같은 착지로 다시 고르게
    한다. 행을 다시 넣지 않는다. 표시는 앞으로만 되돌린다 — 실린 착지는 모두 옛 표시 뒤의 것이라 그 사이에 빈 착지가 없다."""
    with _tx(conn):
        if landed:
            ph = ",".join("?" * len(landed))
            (low,) = conn.execute(f"SELECT MIN(work_id) FROM merge_submission WHERE id IN ({ph})", landed).fetchone()
            if low:
                _put_setting(conn, AFTER_CURSOR_PREFIX + repo, min(_after_cursor(conn, repo), low - 1))
    print(f"[team_queue] {repo} 머지 뒤 작업 끝나지 않음 — 착지 {landed} 를 다시 고른다: {why}",
          file=sys.stderr, flush=True)


def record_after(conn, row, state, result):
    """`merge_after` 결과. 실행기가 돌린 `command` 작업의 결과를 적고, 돌려받은 `session`·`plugin` 작업을 콘솔이
    띄운다(`batch._launch` 의 저장소 갈래, preflight F7). 작업마다 `batch_run` 한 줄. 실패가 있으면 실린 착지의 요청
    이슈마다 `[머지 훅 실패] <작업> — …` 와 알림 한 건. 큐는 세우지 않는다 — 착지는 이미 끝난 사실이다.
    한 트랜잭션이 아니다 — `batch_mark_run`·`add_log` 가 줄마다 커밋하므로 중간 예외면 앞 줄만 남는다(기록일 뿐이다).
    「끝나지 않음」이면 실패로 치지 않고 착지 표시를 되돌린다(`_after_not_done`)."""
    p = row.get("payload") or {}
    repo, landed = p.get("repo") or "", [int(x) for x in (p.get("landed") or [])]
    if state == "done" and result.get("not_done"):
        _after_not_done(conn, repo, landed, result["not_done"])
        return
    subs = [s for s in (tracker.sub_get(conn, x) for x in landed) if s is not None]
    issues = list(dict.fromkeys(i for s in subs for i in _issues_of_requests(conn, _request_ids(s))))
    import batch      # 지연 import — batch 는 무겁고 team_queue 를 모른다
    jobs = {repo_jobs.task_key_of(repo, j["key"]): j for j in batch.merge_hook_jobs(conn, repo)}
    failed = []
    if state != "done":
        failed.append(("merge_after", _reason(state, result)))
    else:
        for r in result.get("ran") or []:
            # 이력 칸도 꼬리를 남겨 줄인다 — 실패 이유는 출력 끝에 선다(이슈 #2379)
            key, ok, detail = str(r.get("key") or ""), bool(r.get("ok")), repo_jobs.brief(r.get("detail"), 300)
            if key in jobs:
                tracker.batch_mark_run(conn, jobs[key]["id"], None, "", ok, detail)
            if not ok:
                failed.append((key, detail))
        refs = "·".join(f"#{s['id']}" for s in subs)
        line = f"{repo} 에 제출 {refs} 이 착지했다 — 머지 뒤 작업이다."
        for key in result.get("launch") or []:
            job = jobs.get(str(key))
            if job is None:
                failed.append((str(key), "켜진 머지 뒤 작업 행이 없다"))
                continue
            try:
                ok, detail, _consume = batch._launch(job, {"id": None, "dow": "*", "at": _now()[11:16]}, prefix=line)
            except Exception as e:                              # noqa: BLE001 — Refused 포함
                ok, detail = False, f"{e.__class__.__name__}: {e}"[:300]
            tracker.batch_mark_run(conn, job["id"], None, "", True if ok is None else ok, str(detail))
            if ok is False:
                failed.append((job["name"], str(detail)))
    if not failed:
        return
    for iid in issues:
        for name, detail in failed:
            try:
                tracker.add_log(conn, iid, repo_jobs.fail_line(name, detail))
            except Exception:                                   # noqa: BLE001 — 로그 실패가 알림을 막으면 안 된다
                pass
    _notify(conn, "after_failed", subs[-1] if subs else None, repo=repo, failed=failed, issues=issues)


# ── 제출자 실행기의 개인 락 일(`submit`·`submit_after`) ─────────────────────────────

def record_submit(conn, row, state, result):
    """`submit` 결과(하위 설계 4 의 4.2). 「끝나지 않음」 → 같은 일을 `not_before` 를 붙여 다시 넣는다(실패 아님,
    preflight F4). `too_big` → 제출 줄은 생기지 않았다 — 제출자에게 「묶음이 50MB 를 넘는다(커밋 N개) — 개인 develop 이
    오래 안 올라갔다」를 알린다(`submit_too_big`). `submitted` → 제출자에게 `submitted`. `empty` 와 실패는 남기기만 한다
    (다음 제출 시각에 다시 뜬다)."""
    p = row.get("payload") or {}
    repo = p.get("repo") or ""
    if state == "done" and result.get("not_done"):
        nid = work.requeue_later(conn, row)
        print(f"[team_queue] 제출 끝나지 않음 — 일 #{nid} 로 다시 넣었다({repo}, 실행기 {row.get('executor_id')}):"
              f" {result['not_done']}", file=sys.stderr, flush=True)
        return
    if state != "done":
        print(f"[team_queue] 제출 일 #{row.get('id')} {state}({repo}): {_reason(state, result)}",
              file=sys.stderr, flush=True)
        return
    if result.get("too_big"):
        commits = result.get("commits")
        _notify(conn, "submit_too_big", None, executor=row.get("executor_id"), user=row.get("requested_by") or "",
                repo=repo, commits=commits, bytes=result.get("bytes"),
                text=f"묶음이 50MB 를 넘는다(커밋 {commits}개) — 개인 develop 이 오래 안 올라갔다")
    elif result.get("submitted"):
        _notify(conn, "submitted", tracker.sub_get(conn, int(result["submitted"])))


def record_submit_after(conn, row, state, result):
    """`submit_after` 결과(하위 설계 4 의 9.2). 「끝나지 않음」 → 같은 일을 `not_before` 를 붙여 다시 넣는다(preflight F4).
    `fast_forwarded`·`kept`·실패는 남기기만 한다 — `kept` 는 다음 착지 뒤 `submit_after` 가 다시 따라잡고, 실패해도
    해가 없다(7.3)."""
    p = row.get("payload") or {}
    if state == "done" and result.get("not_done"):
        nid = work.requeue_later(conn, row)
        print(f"[team_queue] 따라잡기 끝나지 않음 — 일 #{nid} 로 다시 넣었다(제출 #{p.get('submission')}):"
              f" {result['not_done']}", file=sys.stderr, flush=True)
        return
    if state != "done" or result.get("kept"):
        why = _reason(state, result) if state != "done" else f"개인 develop 이 그새 움직였다({result['kept']})"
        print(f"[team_queue] 따라잡기 안 함(제출 #{p.get('submission')}, 일 #{row.get('id')}): {why}",
              file=sys.stderr, flush=True)


# ── 관리자·제출자 손잡이(8.1·8.2) — 권한은 부르는 라우트가 잰다 ─────────────────────

def approve(conn, sid, by):
    """손 승인 — `waiting` 인 제출을 준비 전(`approved`)으로. 바꿨으면 True(preflight F12)."""
    with _tx(conn):
        sub = tracker.sub_get(conn, sid)
        ok = sub is not None and sub["state"] == "waiting"
        if ok:
            tracker.sub_set(conn, sid, state="approved", detail=f"손 승인({by})", commit=False)
    return ok


def hold(conn, sid, admin_id):
    """제출 하나 보류(8.2) — 준비·착지를 내주지 않는다. 도는 게이트는 끊지 않는다. 쥔 예약은 푼다. 예약 줄 자리도
    놓는다 — 풀어도 되찾지 않고, 다음에 또 밀리면 다시 줄에 선다. 바꿨으면 True."""
    promoted, ok = None, False
    with _tx(conn):
        sub = tracker.sub_get(conn, sid)
        ok = sub is not None and sub["state"] in tracker.SUB_OPEN_STATES and sub["held_by"] is None
        if ok:
            promoted = _release_reservation(conn, sub)
            tracker.sub_set(conn, sid, held_by=admin_id, hold_at=_now(), commit=False)
    _run_after(_promoted(conn, promoted), None)
    return ok


def unhold(conn, sid):
    """보류 풀기 — 초록이 있던 제출은 푼 시각을 초록이 닿은 시각으로 쳐 줄 끝에 선다(8.2). 바꿨으면 True."""
    with _tx(conn):
        sub = tracker.sub_get(conn, sid)
        ok = sub is not None and sub["held_by"] is not None
        if ok:
            cols = {"held_by": None, "hold_at": None}
            if sub["gated_at"]:
                cols["gated_at"] = _now()
            tracker.sub_set(conn, sid, commit=False, **cols)
    return ok


def cancel(conn, sid, by):
    """제출 취소(착지 전, 8.1) → `canceled`. 쥔 예약을 풀고 줄 서 있던 그 제출의 일을 거둔다. 도는 준비·게이트는 끊지
    않는다(늦은 결과는 버려진다). 착지 일이 나가 있으면(`leased`·`started`·`uncertain`) `Conflict` — push 를 되돌릴 수
    없다. 끝난 제출이면 False."""
    promoted = None
    with _tx(conn):
        sub = tracker.sub_get(conn, sid)
        if sub is None or sub["state"] not in tracker.SUB_OPEN_STATES:
            return False
        w = conn.execute("SELECT kind, state FROM work WHERE id=?", (sub["work_id"],)).fetchone() \
            if sub["work_id"] else None
        if w is not None and w[0] == "merge_land" and w[1] in ("leased", "started", "uncertain"):
            raise Conflict(f"제출 #{sid} 는 착지 중이라 취소할 수 없다", sid)
        if w is not None:
            conn.execute("UPDATE work SET state='cancelled', result=?, updated=? WHERE id=?"
                         " AND state IN ('queued','uncertain')",
                         (json.dumps({"cancelled_by": by}), _now(), sub["work_id"]))
        promoted = _release_reservation(conn, sub)
        tracker.sub_set(conn, sid, state="canceled", work_id=None, detail=f"취소({by})", commit=False)
    _run_after(_promoted(conn, promoted), None)
    return True


def halt(conn, repo, by):
    """팀 큐 정지(관리자 손) — 그 저장소의 준비·착지를 내주지 않는다. 바꿨으면 True."""
    with _tx(conn):
        ok = not _halted(conn, repo)
        if ok:
            _put_setting(conn, halt_key(repo), "1")
    if ok:
        print(f"[team_queue] {repo} 팀 큐 정지({by})", file=sys.stderr, flush=True)
    return ok


def unhalt(conn, repo, by):
    """팀 큐 정지 해제. 연달은 빨강 기록도 비운다 — 풀린 뒤 빨강 하나로 다시 서지 않게. 정지였으면 True."""
    with _tx(conn):
        ok = _halted(conn, repo)
        if ok:
            _put_setting(conn, halt_key(repo), "0")
            _put_setting(conn, GATE_LAST_PREFIX + repo, "[]")
    if ok:
        print(f"[team_queue] {repo} 팀 큐 정지 해제({by})", file=sys.stderr, flush=True)
    return ok


# 「확인 불가 풀기」가 받는 종류 — 팀 큐 몫(관리자, `/merge/team/uncertain-clear/<일>`)과 개인 큐 몫(그 실행기 주인,
# `/merge/work/<일>/uncertain-clear`). 누가 풀 수 있는지는 부르는 라우트가 종류로 가른다.
TEAM_UNCERTAIN_KINDS = ("merge_land", "gate", "merge_prepare")
# `submit_after` 는 확인 불가가 되면 곧바로 저절로 풀린다(`_on_submit_after_uncertain`) — 여기 든 것은 그 몫이 실패했을 때의
# 뒷길이다(주인이 `/merge` 에서 본다).
PERSONAL_UNCERTAIN_KINDS = ("merge_local", "submit", "submit_after")


def clear_uncertain(conn, work_id, by):
    """「확인 불가 풀기」(7.3) — `uncertain` 인 일을 `cancelled` 로 돌린다. `merge_land` 면 그 제출은 `failed`(`work_id`
    는 그 착지 일로 남는다 — 실제 push 가 늦게 보고되면 `landed` 로 고친다). `gate` 면 같은 M 으로 새 게이트(사람이 다시
    누른 것). `merge_prepare` 면 준비 전으로. 개인 큐 몫(룰링 T11a·T13b)은 `_clear_personal_uncertain`. 풀었으면 True."""
    row = work._get(conn, work_id)
    if row is not None and row["state"] == "uncertain" and row["kind"] in PERSONAL_UNCERTAIN_KINDS:
        return _clear_personal_uncertain(conn, row, by)
    if row is None or row["state"] != "uncertain" or row["kind"] not in TEAM_UNCERTAIN_KINDS:
        return False
    p, kind = row["payload"], row["kind"]
    promoted = None
    with _tx(conn):
        cur = conn.execute("UPDATE work SET state='cancelled', result=?, updated=? WHERE id=? AND state='uncertain'",
                           (json.dumps({"cancelled_by": by}), _now(), work_id))
        if cur.rowcount != 1:
            return False
        sub = tracker.sub_get(conn, p.get("submission"))
        if sub is None or sub["work_id"] != work_id:
            pass
        elif kind == "merge_land" and sub["state"] == "running":
            promoted = _release_reservation(conn, sub)
            tracker.sub_set(conn, sub["id"], state="failed", uncertain=None,
                            detail=f"확인 불가 풀기({by}) — 머지 실행기가 착지 도중 멈췄다", commit=False)
        elif kind == "gate" and sub["state"] == "running" and sub["m_sha"] == p.get("m_sha"):
            gid = _enqueue_gate(conn, sub, sub["m_sha"], _deadline(conn, sub))
            tracker.sub_set(conn, sub["id"], work_id=gid, detail=f"확인 불가 풀기({by}) — 같은 M 으로 다시 게이트",
                            commit=False)
        elif kind == "merge_prepare" and sub["state"] == "approved":
            tracker.sub_set(conn, sub["id"], work_id=None, commit=False)
    _run_after(_promoted(conn, promoted), None)
    return True


UNCERTAIN_CLEARED_WHY = "확인 불가를 사람이 풀었다 — 실행기가 머지 도중 멈췄을 수 있다. 그 체크아웃을 본 뒤 재시도하라"


def _clear_personal_uncertain(conn, row, by):
    """개인 큐의 확인 불가 풀기(룰링 T11a·T13b) — 그 실행기의 개인 락을 쥔 `merge_local`·`submit` 이 결과 없이 `uncertain`
    이면 그 실행기의 다음 개인 큐 일과 그 저장소의 다음 제출이 선다. 일을 `cancelled` 로 돌리고 주인에게 알린다.

    - `merge_local`: 그 일이 맡은 요청(`running`, 시작 보고가 안 닿았으면 `approved`)을 `failed` 로 — 다시 돌릴 수 있는
      상태다(「재시도」). `approved` 로 두지 않는 것은 1분 검사가 사람 확인 없이 다시 넣기 때문이다 — 실행기가 머지를
      마쳤다면 다시 머지하면 빈 머지 커밋이 생긴다(재시도 확인 문구와 같은 까닭). 실행기가 나중에 잰 결과를 보고해도
      일이 끝났으므로 버려진다.
    - `submit`: 일만 끝낸다. 제출 줄이 이미 생겼으면 그 제출은 산다(7.3). 다음 시각이나 「지금 제출」이 다시 낸다.
    - `submit_after`: 일만 끝낸다(다시 돌려도 해가 없다 — 다음 착지의 따라잡기가 다시 한다). 보통은 확인 불가 몫이 이미
      풀었다(`_on_submit_after_uncertain`)."""
    p = row["payload"] or {}
    rid = p.get("request") if row["kind"] == "merge_local" else None
    req = None
    with _tx(conn):
        cur = conn.execute("UPDATE work SET state='cancelled', result=?, updated=? WHERE id=? AND state='uncertain'",
                           (json.dumps({"cancelled_by": by}), _now(), row["id"]))
        if cur.rowcount != 1:
            return False
        if isinstance(rid, int):
            req = tracker.merge_req(conn, rid)
            marked = req is not None and conn.execute(
                "UPDATE merge_request SET state='failed', detail=?, updated=? WHERE id=?"
                " AND (work_id=? OR work_id IS NULL) AND state IN ('approved','running')",
                (f"{UNCERTAIN_CLEARED_WHY}({by})", _now(), rid, row["id"])).rowcount == 1
            if not marked:
                req = None
    if req is not None:
        tracker.add_log(conn, req["issue_id"], f'[확인 불가 풀기] {req["branch"]} — {by} 가 풀었다. 요청은 failed 로'
                        " 내렸다 — 그 실행기 체크아웃을 본 뒤 재시도하라")
        merge_worker._coord_after(rid, "failed", UNCERTAIN_CLEARED_WHY)
    what = (f"큐 {rid} 머지(일 #{row['id']})" if row["kind"] == "merge_local"
            else f"{'따라잡기' if row['kind'] == 'submit_after' else '제출'} 일 #{row['id']}")
    text = f"{what} 확인 불가를 {by} 가 풀었다" + (" — 요청은 failed(재시도할 수 있다)" if req is not None else "")
    # 받는 사람은 그 개인 큐의 주인(그 일의 실행기 주인, 7.4) — 시킨 사람 칸을 넘기지 않는다
    _notify(conn, "uncertain_cleared", None, executor=row.get("executor_id"), user=None, repo=p.get("repo") or "",
            text=text)
    return True


# ── 확인 불가(7.3, preflight F5) — `work.expire`·`work.report(state="uncertain")` 가 부른다 ─────────

def on_uncertain(conn, row):
    """팀 일이 결과 없이 `uncertain` 이 됐다 — 종류마다 갈래."""
    {"gate": on_gate_uncertain, "merge_land": _on_land_uncertain, "merge_prepare": _on_prepare_uncertain,
     "merge_after": _on_after_uncertain, "submit_after": _on_submit_after_uncertain}.get(
        row["kind"], lambda _c, _r: None)(conn, row)


def _uncertain_gates(conn, sub, m_sha):
    """그 제출·그 M 의 `uncertain` 인 게이트 수 — 첫 번째면 자동으로 한 번 더, 아니면 사람에게. 사람이 다시 누른
    (`clear_uncertain`) 앞 게이트도 세므로, 다시 누른 뒤의 확인 불가는 자동 재시도 없이 바로 사람에게 간다(7.3)."""
    n = 0
    for (payload,) in conn.execute("SELECT payload FROM work WHERE kind='gate' AND executor_id=? AND state='uncertain'",
                                   (sub["executor"],)):
        try:
            p = json.loads(payload)
        except (TypeError, ValueError):
            continue
        n += p.get("submission") == sub["id"] and p.get("m_sha") == m_sha
    return n


def on_gate_uncertain(conn, work_row):
    """게이트 확인 불가(Y13) — 게이트는 부작용이 없어 같은 M 으로 새 게이트를 한 번 자동으로 넣는다. 같은 M 의 두 번째
    확인 불가면 제출자와 관리자에게 넘긴다(「확인 불가 — 제출자 실행기」). 쥔 예약은 푼다(5.5, Y18 — 꺼진 PC 하나가
    팀 착지를 세우지 않게). 지금 맡은 게이트가 아니면 아무것도 안 한다."""
    p = work_row.get("payload") or {}
    sid, m_sha = p.get("submission"), p.get("m_sha")
    after = []
    with _tx(conn):
        sub = tracker.sub_get(conn, sid)
        if sub is None or sub["state"] != "running" or sub["m_sha"] != m_sha or sub["work_id"] != work_row["id"]:
            _drop("게이트 확인 불가", work_row, sid, "지금 맡은 게이트가 아니다")
            return
        if sub["reserved"]:                 # 쥔 예약도, 예약 줄 자리도 — 꺼진 PC 가 예약을 넘겨받지 않게
            after += _promoted(conn, _release_reservation(conn, sub))
        if _uncertain_gates(conn, sub, m_sha) <= 1:
            gid = _enqueue_gate(conn, sub, m_sha, _deadline(conn, sub))
            tracker.sub_set(conn, sid, work_id=gid, detail="게이트 확인 불가 — 같은 M 으로 한 번 더(자동)", commit=False)
        else:
            tracker.sub_set(conn, sid, detail="확인 불가 — 제출자 실행기(제출자나 관리자가 다시 누른다)", commit=False)
            after.append(lambda s: _notify(conn, "gate_uncertain_twice", s))
    _run_after(after, tracker.sub_get(conn, sid))


def _on_land_uncertain(conn, work_row):
    """착지 확인 불가 — 다시 하지 않는다(push 가 됐을 수 있다). 그 제출에 표시를 세우고, 그 머지 실행기에는 장부(재기 때
    잰 결과)나 관리자의 「확인 불가 풀기」가 올 때까지 팀 일을 내주지 않는다(`next_team_work` ⑤). 관리자 알림."""
    sid = (work_row.get("payload") or {}).get("submission")
    marked = False
    with _tx(conn):
        sub = tracker.sub_get(conn, sid)
        if sub is not None and sub["state"] == "running" and sub["work_id"] == work_row["id"]:
            tracker.sub_set(conn, sid, uncertain=_now(), detail="확인 불가 — 머지 실행기 장부를 기다림", commit=False)
            marked = True
    if marked:
        _run_after([lambda s: _notify(conn, "land_uncertain", s)], tracker.sub_get(conn, sid))


def _on_prepare_uncertain(conn, work_row):
    """준비 확인 불가 — 준비는 base 를 건드리지 않으므로 준비 전으로 돌린다(다음에 다시 고른다)."""
    sid = (work_row.get("payload") or {}).get("submission")
    with _tx(conn):
        sub = tracker.sub_get(conn, sid)
        if sub is not None and sub["state"] == "approved" and not sub["m_sha"] and sub["work_id"] == work_row["id"]:
            tracker.sub_set(conn, sid, work_id=None, commit=False)


def _on_after_uncertain(conn, work_row):
    """머지 뒤 작업 확인 불가 — 다시 돌리지 않는다. 다시 돌려도 되는 것은 멱등인 작업뿐인데(7.3) 콘솔은 그것을 모른다.
    팀 락은 쥐지 않는다 — `work.lease` 는 `leased`·`started` 만 팀 락으로 세므로 그 머지 실행기는 다음 팀 일을 받는다.
    덮은 착지 표시(`AFTER_CURSOR_PREFIX`)는 내줄 때 이미 옮겼으므로 같은 착지로 `merge_after` 가 또 나가지 않는다.
    관리자와 그 저장소 사람에게 알린다(`after_failed`, why=`uncertain`) — 돌았는지 모르는 작업은 사람이 본다."""
    p = work_row.get("payload") or {}
    landed = [int(x) for x in (p.get("landed") or [])]
    print(f"[team_queue] {p.get('repo')} 머지 뒤 작업 확인 불가(일 #{work_row.get('id')}, 착지 {landed}) — 다시 돌리지"
          " 않는다", file=sys.stderr, flush=True)
    _run_after([lambda s: _notify(conn, "after_failed", s, why="uncertain", work=work_row.get("id"))],
               tracker.sub_get(conn, landed[-1]) if landed else None)


SUBMIT_AFTER_AUTO_CLEAR = "자동(7.3)"


def _on_submit_after_uncertain(conn, work_row):
    """따라잡기 확인 불가 — 다시 돌려도 해가 없으므로(7.3 「그냥 끝낸다」) 사람 손 없이 곧바로 `cancelled` 로 푼다. 두면
    개인 락이 `uncertain` 까지 세어 그 실행기의 개인 큐(`merge_local`·`submit`·`submit_after`)가 영영 선다. 실행기가
    아직 돌고 있었으면 그 flock 이 다음 개인 큐 일을 「끝나지 않음」으로 돌려보내고(다시 넣는다), 늦게 닿은 결과는
    `work._settle_cancelled` 를 지나 기록 몫(`record_submit_after`, 남기기만)으로 간다 — 두 번 도는 일은 없다. 개인
    develop 이 덜 따라잡혔으면 다음 착지의 따라잡기가 다시 한다."""
    p = work_row.get("payload") or {}
    if work.settle(conn, work_row["id"], "cancelled", {"cancelled_by": SUBMIT_AFTER_AUTO_CLEAR}, how="auto"):
        print(f"[team_queue] 따라잡기 확인 불가 — 저절로 풀었다(제출 #{p.get('submission')}, 일 #{work_row.get('id')},"
              f" 실행기 {work_row.get('executor_id')})", file=sys.stderr, flush=True)


# ── 등록(팀 모드만) ───────────────────────────────────────────────────────────

def register_records():
    """기록 몫과 확인 불가 몫을 일 표에 붙인다. 이미 붙은 처리기(실행기 데몬의 몫)는 그대로 둔다 — 기록 몫만 단다.
    개인 큐 `merge_local` 의 기록 몫(`merge_worker.record_merge_local`, Task 11)도 여기서 단다 — 팀 콘솔 기동 때 한 자리."""
    for kind, fn in (("merge_prepare", record_prepare), ("gate", record_gate), ("merge_land", record_land),
                     ("merge_after", record_after), ("submit", record_submit), ("submit_after", record_submit_after),
                     ("merge_local", merge_worker.record_merge_local)):
        work.register(kind, work._HANDLERS.get(kind), record=fn)
    for kind in ("merge_prepare", "gate", "merge_land", "merge_after", "submit_after"):
        work.register_uncertain(kind, on_uncertain)
    work.register_started("merge_local", merge_worker.on_local_started)   # 요청을 running 으로는 시작 보고 때(Task 11)


if config.is_team():
    register_records()
