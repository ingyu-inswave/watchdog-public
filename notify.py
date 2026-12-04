"""알림 원장 — 모든 알림이 지나는 단일 통로(이슈 #134).

**발송은 `_dispatch` 뿐이다.** 이 모듈만 부른다(그물:
tests/test_notify_net.py). 우회하면 그 알림은 알림함에 안 남고 조용시간·
음소거도 안 탄다 — 이 판이 없애려던 상태로 그 알림만 되돌아간다.

계약 두 개:
- **예외를 밖으로 안 흘린다.** 호출부 일곱은 전부 본업(머지·배치·이슈 닫기)
  중간에서 부른다. 알림이 본업을 죽이면 안 된다.
- **원장 쓰기가 실패해도 발송은 시도한다.** 순서는 적재가 먼저지만 적재
  예외를 삼키고 계속 간다. 원장 때문에 알림이 끊기면 이 판은 개악이다.
"""
import datetime
import json
import os
import re
import sys

import config
import people
import sinks
import tracker

KINDS = ("watch_fail", "watch_ok", "blocked", "session_end", "chain_done",
         "next_round", "launch_blocked", "plan_ready", "decision",
         "remind", "merge", "batch", "push_resume", "merge_resume",
         "decision_resume", "cal_soon", "nightly", "docs_stale", "ci", "quiet_digest", "dep_unblocked",
         # 사람 기억에 걸려 있던 트리거의 알림화(이슈 #363). 둘 다 **요구**라
         # NOTICE_KINDS 에 넣지 않는다 — 초안은 보내야 끝나고, 라이선스는
         # 갈아야 끝난다(알림 자체로 일이 끝나는 「통지」가 아니다).
         "mail_draft", "license",
         # 고객 번들 DDL 사본 드리프트(이슈 #360). **요구**다 — 사본을 맞추거나
         # 그 사이트 담당자에게 넘겨야 끝난다.
         "ddl_drift",
         # Hazelcast 보안 권고 감시(이슈 #2011). **요구**다 — 새 권고는 판정 이슈를 닫아야, 못 본 회차는
         # gh 인증을 고쳐야 끝난다.
         "hz_advisory",
         # 판 밖 발견 즉시 발사(이슈 #768). **요구**다 — 사람 판정 게이트를 뺀
         # 대신 이 알림이 사람이 발사를 보고 거부할 기회라 NOTICE_KINDS 에
         # 넣지 않는다(`next_round` 가 요구인 것과 같다).
         "spawn",
         # 조정자(이슈 #841) — 조각 사건을 다섯 번 못 보냈다는 것처럼 사람이 조정자를
         # 살펴야 하는 일이다. **요구**라 NOTICE_KINDS 에 넣지 않는다.
         "coord",
         # 이슈 관리인 회차 요약(이슈 #914). **요구**다 — 사람 몫·제안은 사람이 봐야
         # 끝난다. NOTICE_KINDS 에 넣지 않는다.
         "steward",
         # 폰 발송 거르기(이슈 #1231). 둘 다 **요구**다 — `merge_fail` 은 머지 실패를
         # 통지인 `merge` 에서 떼어 낸 것이라(실패는 사람이 손봐야 끝난다) 폰에 가야
         # 하고, `notice_digest` 는 보류한 통지를 낮에 세어 알리는 묶음이라 그 자신이
         # 통지면 묶음까지 보류된다.
         "merge_fail", "notice_digest",
         # 세션 리포트 링크를 둘로 가른다(이슈 #1236). 옛날엔 둘 다 `other` 라 「끝났다」와 「봐 달라」가
         # 폰에서 같은 소리였다 — 사람이 종류별 받는 방식(`deliver_of`)을 따로 고르려면 종류가 달라야 한다.
         # 둘 다 **요구**다(리포트를 읽고 머지·답을 해야 끝난다). 기본은 중요도대로(세션이 보내는 3, 소리).
         "report_done", "report_ask",
         # 매일 판 장부 점검(이슈 #1779 D7). **요구**다 — 멈춘 트랙을 사람이 다시 잇거나 닫아야 끝난다. 마감(`remind`)과
         # 종류를 따로 두어야 사람이 「마감」을 음소거해도 점검은 온다.
         "pan_check",
         # 위임 처분 요약(이슈 #1963). **요구**다 — 위임 이슈를 사람이 보고 되돌릴 기회다. 통지면 기본 설정
         # (`phone_notice=hold`)에서 낮 묶음이 되어 「보고됨」이 안 찍히고 띄움 막기가 안 풀린다(설계 6.3).
         "dispose",
         # 권한 창 폰 답(이슈 #1992). **요구**다 — 사람이 승인·거절해야 세션이 이어 간다.
         "perm_ask",
         "briefing", "other")

# 알림 두 갈래 — **통지**(일어난 일)와 **요구**(사람이 할 일이 남은 것).
#
# 2026-09-12 평가 실측: 읽힘률이 W33 68건·미확인 0% → W36 402건·미확인 99%
# 로 무너졌는데도 홈 배지는 "미확인 596건"을 내밀고 있었다 — **읽을 수 없는
# 양을 읽으라는 배지**는 사람이 배지 전체를 버리게 만든다. #534 는 그래서
# 알림함과 배지만 갈랐고, 폰은 여전히 통지로도 울렸다(2026-10 실측: 평일 폰
# 알림 ~141건 중 할 일이 남은 것은 ~32%). #1231 이 폰 발송도 가른다 — 통지는
# 원장에만 남고(사유 `notice`) 낮 묶음(`notice_digest`)이 건수로 알린다.
#
# **왜 이 일곱인가**: 전부 "끝났다"·"다시 돈다"의 통보라 읽고 나서 할 일이
# 남지 않는다 — 머지 완료·세션 종료·감시 복구·사슬 완주와 멈췄던 push·머지·
# 결정 대기의 재개. watch_ok 가 여기 있고 그 짝인 watch_fail 이 요구로 남는
# 것이 이 경계를 가장 잘 보여 준다(고장은 사람을 부르고, 복구는 알려만 준다).
# 같은 이유로 머지 **실패**는 `merge_fail`(요구)로 따로 있다.
#
# **경계 — gate_of 는 여전히 갈래를 모른다.** 보류는 emit_detail 개인 갈래 한
# 자리이고(설정 `notify.phone_notice=send` 로 되돌린다 — 종류별 받는 방식 `notify.deliver`
# 가 있으면 그것이 이긴다, 이슈 #1236 `deliver_of`), 팀 모드·gate_of 는 한
# 줄도 안 바뀐다(tests/test_notify.py::test_gate_of_is_blind_to_the_notice_class
# 가 그 경계의 파수꾼이다). 통지 행도 원장엔 그대로 쌓인다 — 지우면 낮 묶음이
# 셀 것도, 이 결정을 되돌릴 증거도 없어진다.
#
# 분류는 **화이트리스트**다 — 목록 밖은 전부 요구다. 아무도 분류 안 한 새
# 종류가 배지와 폰에서 조용히 사라지는 쪽이 더 나쁜 고장이라, 모르면 사람을 부른다.
NOTICE_KINDS = ("merge", "session_end", "watch_ok", "chain_done",
                "push_resume", "merge_resume", "decision_resume")

URGENT = 5          # 이 우선순위부터 조용시간을 관통한다
KEEP_DAYS = 30      # 보존 = dedup 창(둘이 어긋나면 되살아나는 알림이 생긴다)
BURST_MIN = 10      # 몰림 창 — 같은 이슈 알림이 닿은 뒤 이 분 안의 다음 것은 안 울린다

# 재알림 간격(이슈 #1321) — 같은 날 같은 제목의 **이 종류** 알림이 폰에 몇 번 닿았나에 따라 다음 것을 보낼 수 있는
# 최소 간격(분). 첫 번째는 바로, 두 번째는 앞의 것이 닿은 지 60분 뒤, 세 번째는 240분 뒤, 그다음은 그날 끝까지
# 안 보낸다(날짜가 바뀌면 다시 첫 번째다). 2026-09-28~10-27 사본 실측: 발사 차단이 한 이슈에 하루 18회 같은
# 제목으로 폰에 닿았다.
# 결정(`decision`, 이슈 #1334)은 **그 이슈에 앞서 폰에 간 뒤 아직 답이 없는 열린 결정이 있을 때만** 간격에 건다
# (`_decision_unseen`). 결정이 「알렸다」(True)로 돌아오면 호출부가 `notified_at` 을 찍어 자동 확정·발사 차단 기한(60분)
# 이 시작되는데, 앞 결정에 다 답하고 떠난 사람에게는 새 결정이 폰에 안 가 15분 예고에만 기대게 된다(#1321 리뷰
# Important 1). 안 본 결정이 남아 있으면 사람은 아직 그 이슈를 보러 오지 않았고, 와서 열린 결정을 함께 본다.
BACKOFF_KINDS = ("launch_blocked", "decision")
BACKOFF_MIN = (60, 240)

DEFAULTS = {"quiet_from": "22:00", "quiet_to": "07:30", "min_prio": 1,
            "phone_notice": "hold", "digest_at": ("12:00", "18:00")}

# 종류별 받는 방식(이슈 #1236, 개인 모드만) — 설정 `notify.deliver` 의 값 네 가지. 빈 값(설정 없음)은 「중요도대로」다.
# 폰 ntfy 는 중요도로 울림을 가른다(4~5 배너, 3 소리, 2 무음) — 그래서 배너·소리는 보내는 note 의 중요도만 바꾼다.
DELIVER_MODES = ("banner", "sound", "digest", "off")
DELIVER_PRIO = {"banner": 4, "sound": 3}


def _deliver_prio(mode, prio):
    """폰에 실을 중요도 — 배너는 「최소 4」다. prio 5(긴급 `watch_fail`)를 배너로 골랐다고 4 로 내리지 않는다."""
    if mode == "banner":
        return max(prio, DELIVER_PRIO["banner"])
    return DELIVER_PRIO.get(mode, prio)
# 묶음 알림 자신은 받는 방식을 못 고른다 — `notice_digest` 를 낮 묶음으로 돌리면 묶음이 다음 묶음에 세어지는
# 고리가 되고, 끄는 것도 설정 화면에서 안 연다(묶음을 끄는 자리는 `digest_at` 빈 값이다).
DIGEST_SELF = ("notice_digest", "quiet_digest")


def _now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def _hm(value, fallback):
    """'HH:MM' → 자정으로부터의 분. 사람이 손으로 넣은 값이라 못 믿는다."""
    try:
        h, m = str(value).split(":")
        h, m = int(h), int(m)
        if 0 <= h < 24 and 0 <= m < 60:
            return h * 60 + m
    except (ValueError, AttributeError):
        pass
    return fallback


_HHMM = re.compile(r"\d\d:\d\d")


def parse_digest_at(raw):
    """낮 묶음 시각 목록 `"12:00,18:00"` → 정렬된 `("12:00", "18:00")`. 설정 폼도 이것으로 정규화한다.

    사람이 손으로 넣은 값이라 조각마다 거른다 — 두 자리 `HH:MM` 이 아니거나(`9:5`) 시각이 아니면(`25:00`)
    그 조각만 버리고 나머지는 산다. 빈 문자열은 「묶음 끔」이라 빈 튜플이다."""
    out = set()
    for part in str(raw or "").split(","):
        part = part.strip()
        if _HHMM.fullmatch(part) and _hm(part, None) is not None:
            out.add(part)
    return tuple(sorted(out))


def parse_deliver(raw):
    """`"spawn=digest,merge=banner"` → `{"spawn": "digest", "merge": "banner"}`. 설정 폼도 이것으로 정규화한다.

    사람이 손으로 넣을 수 있는 값이라 조각마다 거른다 — 모르는 종류·모르는 방식·묶음 알림 자신(`DIGEST_SELF`)은
    그 조각만 버린다. 같은 종류가 두 번 나오면 뒤의 것이 이긴다."""
    out = {}
    for part in str(raw or "").split(","):
        kind, sep, mode = part.partition("=")
        kind, mode = kind.strip(), mode.strip()
        if sep and kind in KINDS and kind not in DIGEST_SELF and mode in DELIVER_MODES:
            out[kind] = mode
    return out


def deliver_of(kind, pref):
    """이 종류가 폰에 어떻게 가나 — `banner`·`sound`·`digest`·`off`, 또는 빈 값(중요도대로 = 옛 동작).

    **명시한 설정이 이긴다**(`pref["deliver"]`). 없으면 옛 분류를 그대로 읽는다 — 음소거(`mute_kinds`)는 `off`,
    통지 종류는 `phone_notice=hold` 일 때 `digest`. 그래서 `notify.deliver` 를 한 번도 안 쓴 사람은 바이트 하나
    안 바뀐다. 옛 두 설정을 지우지 않고 기본으로 읽는 이유도 같다 — 설정 화면을 처음 저장하기 전까지 옛 음소거가
    살아 있어야 한다. 순수 함수다(개인 모드 `emit_detail`·낮 묶음·설정 화면이 같은 답을 본다)."""
    mode = (pref.get("deliver") or {}).get(kind, "")
    if mode in DELIVER_MODES:
        return mode
    if kind in pref.get("mute_kinds", ()):
        return "off"
    if is_notice(kind) and pref.get("phone_notice", DEFAULTS["phone_notice"]) == "hold":
        return "digest"
    return ""


def digest_kinds(pref):
    """받는 방식이 낮 묶음인 종류 집합. 낮 묶음(`tick.check_notice_digest`)은 이것이 비면 안 돌고, 밤사이 묶음
    (`tick.check_quiet_release`)은 낮 묶음이 도는 동안 이 종류를 안 센다 — 한 행은 한 묶음에만 든다."""
    return {k for k in KINDS if deliver_of(k, pref) == "digest"}


# 세션 CLI(`bin/notify --kind`)·`POST /api/notify` 의 `kind` 칸 → 알림 종류. 빈 값은 옛 그대로 `other` 다.
CLI_KINDS = {"": "other", "done": "report_done", "ask": "report_ask"}

_ISSUE_HEAD = re.compile(r"\s*#(\d+)(?!\d)")


def issue_from_title(title):
    """제목 머리의 `#N` → N(예: `"#1226 단말 …"` → 1226), 없으면 None.

    세션 리포트 링크는 이슈 칸 없이 오는 일이 많다. 머리의 번호를 이슈로 읽어야 같은 이슈의 결정 알림과
    몰림(`_burst`)으로 묶인다 — 결정 배너 뒤 몇 분 안의 리포트 링크가 따로 또 울리지 않는다. **머리만** 본다 —
    본문 가운데의 `#N` 은 「이 이슈에 관한 것」이 아니라 언급일 때가 많다."""
    m = _ISSUE_HEAD.match(str(title or ""))
    n = int(m.group(1)) if m else 0
    return n if n > 0 else None


def cli_target(kind_key, issue, title):
    """세션 CLI 알림(`bin/notify`·`/api/notify`)의 (종류, 이슈) — 갈래 키는 `CLI_KINDS` 로 이미 거른 값이다.

    **팀 모드는 예전 그대로 (`other`, 이슈 없음)이다.** 팀 모드는 받는 사람을 종류·이슈로 고르므로(`recipients`)
    이슈를 실으면 리포트가 「관리자 전원」 대신 그 이슈 담당에게만 간다 — #1236 은 개인 모드 판이라 팀 경로의
    동작을 바꾸지 않는다."""
    if config.is_team():
        return "other", None
    return CLI_KINDS[kind_key], (issue if issue else issue_from_title(title))


def in_quiet(minutes, start, end):
    """start==end 는 '조용시간 없음'이다 — 24시간 창으로 읽으면 알림이 죽는다."""
    if start == end:
        return False
    if start < end:
        return start <= minutes < end
    return minutes >= start or minutes < end


def load_pref(conn, user=None):
    """알림 거르기 설정(조용한 시간·최소 중요도·음소거·통지 보류·낮 묶음 시각). `user` 는 사람 설정의 사람이다 —
    개인 모드는 사람을 가리지 않고(None = 개인 모드의 그 사람) 지금처럼 `setting` 표를 읽고, 팀 모드는 그 사람의
    `user_setting` 이다.

    `digest_at` 만은 **없음과 빈 값을 가른다** — 없으면 기본 두 칸, 빈 문자열이면 사람이 묶음을 끈 것(빈 튜플)이다.
    `phone_notice` 는 `send` 일 때만 통지를 폰에 보내고, 그 밖 값은 전부 `hold` 로 읽는다. `deliver` 는 종류별
    받는 방식(`parse_deliver`, 이슈 #1236)이고 실제 판정은 `deliver_of` 가 한다."""
    def _get(key, default=""):
        return people.pref_get(conn, key, user, default)

    raw = _get("notify.mute_kinds")
    digest_raw = _get("notify.digest_at", None)
    try:
        min_prio = int(_get("notify.min_prio") or DEFAULTS["min_prio"])
    except ValueError:
        min_prio = DEFAULTS["min_prio"]
    return {
        "quiet_from": _get("notify.quiet_from") or DEFAULTS["quiet_from"],
        "quiet_to": _get("notify.quiet_to") or DEFAULTS["quiet_to"],
        "min_prio": min_prio,
        "mute_kinds": tuple(k.strip() for k in raw.split(",") if k.strip()),
        "phone_notice": "send" if _get("notify.phone_notice") == "send" else "hold",
        "digest_at": DEFAULTS["digest_at"] if digest_raw is None else parse_digest_at(digest_raw),
        "deliver": parse_deliver(_get("notify.deliver")),
    }


def gate_of(kind, prio, hhmm, pref):
    """'' 통과 | mute | minprio | quiet. dedup 은 DB 를 봐야 해서 emit 이 본다.

    음소거·최소중요도는 urgent 도 못 뚫는다 — 사람이 명시적으로 끈 것이고,
    조용시간은 '지금은 곤란하다'는 시간 축이라 성격이 다르다."""
    if kind in pref.get("mute_kinds", ()):
        return "mute"
    try:
        min_prio = int(pref.get("min_prio", DEFAULTS["min_prio"]))
    except (TypeError, ValueError):
        min_prio = DEFAULTS["min_prio"]
    if prio < min_prio:
        return "minprio"
    if prio >= URGENT:
        return ""
    start = _hm(pref.get("quiet_from"), _hm(DEFAULTS["quiet_from"], 0))
    end = _hm(pref.get("quiet_to"), _hm(DEFAULTS["quiet_to"], 0))
    return "quiet" if in_quiet(_hm(hhmm, 0), start, end) else ""


def _store(conn, at, kind, title, body, url, prio, issue_id, dedup, gate, user_id=None, refs=""):
    """원장 한 행. `user_id` 는 받는 사람이 정확히 한 명일 때의 그 사람(팀 모드) — 개인 모드는 늘 NULL 이고
    칸 이름도 안 적는다(옛 SQL 그대로). `refs` 는 해소 판정 근거의 JSON 글(`_refs_text`, 이슈 #2355)."""
    if user_id is None:
        cur = conn.execute(
            "INSERT INTO notification(at,kind,title,body,url,prio,issue_id,dedup,"
            "gate,refs) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (at, kind, title, body, url, prio, issue_id, dedup, gate, refs))
    else:
        cur = conn.execute(
            "INSERT INTO notification(at,kind,title,body,url,prio,issue_id,dedup,"
            "gate,user_id,refs) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (at, kind, title, body, url, prio, issue_id, dedup, gate, user_id, refs))
    conn.commit()
    return cur.lastrowid


def _refs_text(refs):
    """해소 판정 근거(이슈 #2355) → 원장 `refs` 칸 글. None·빈 dict 는 ''(근거 없음). JSON 으로 못 바꾸면 '' 로 접고
    stderr 한 줄 — 근거를 못 실었을 뿐 알림은 나간다(근거 없음은 「판정 없음」이라 안전한 쪽이다)."""
    if not refs:
        return ""
    try:
        return json.dumps(refs, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError) as e:
        print(f"[notify] 판정 근거를 못 적었다(알림은 나간다): {e}", file=sys.stderr)
        return ""


def _seen(conn, dedup, at, *, sent_only=False):
    if not dedup:
        return False
    since = (datetime.datetime.fromisoformat(at)
             - datetime.timedelta(days=KEEP_DAYS)).isoformat(timespec="seconds")
    # **보낸 것만 '이미 알렸다'로 친다.** 발송이 실패한 행(gate='' 인데 sent=0)
    # 까지 세면 재시도가 영영 막힌다 — ntfy 가 잠깐 죽은 사이의 알림이 통째로
    # 사라지는 길이다(2026-08-21 test_wake_quiet_decisions_publish_failure_retries
    # 가 잡았다, 이슈 #404 Task 10 전엔 옛 4h 재알림 그물의 동명 테스트였다).
    # 게이트에 막힌 행은 사람이 그렇게 정한 것이라 기본은 dedup 에 센다.
    # `sent_only=True` 는 그 기본을 뒤집는 opt-in 이다 — 정해진 시각에 도착
    # 하는 것 자체가 값인 호출부(브리핑)는 게이트만 된 이전 시도를 '이미
    # 도착'으로 치면 안 된다(G1 I-2, briefing._cmd_publish 만 켠다).
    if sent_only:
        cond = "sent=1"
    elif config.is_team():
        # 팀 모드: 웹훅이 없는 것은 고장이 아니라 지원되는 상태라(알림함에만 남는다) 기록된 사건이면 이미 알렸다.
        # 다시 보내야 하는 것은 웹훅이 있는데 못 보낸 행(`발송 실패` 묶음, 아무도 못 받음)뿐이다.
        cond = f"NOT (sent=0 AND gate='' AND send_error LIKE '%{SEND_FAILED}%')"
    else:
        cond = "(sent=1 OR gate<>'')"
    # 거둔 행(`cleared_at`, 이슈 #2354)은 세지 않는다 — 해소돼 폰에서 치운 알림이다. 세면 30일 dedup(`blocked:<bg>`)이
    # 같은 세션의 다음 막힘을 폰에 못 가게 막는다.
    return conn.execute(
        "SELECT 1 FROM notification WHERE dedup=? AND at>=? AND cleared_at IS NULL"
        " AND " + cond + " LIMIT 1",
        (dedup, since)).fetchone() is not None


def _burst(conn, kind, prio, issue_id, url, at):
    """몰림인가 — 같은 이슈(이슈 없는 `other`·세션 리포트 둘이면 같은 주소) **요구**가 `BURST_MIN` 분 안에 이미 **닿았나**.

    **보낸 요구 행(sent=1, 통지 종류 밖) 가운데 중요도가 이번 것 이상인 행만 센다.** 보류·조용시간에 막힌 행까지
    세면 아무것도 안 닿았는데 다음 것도 묶여, 그 이슈는 끝내 폰에 안 온다. 중요도가 낮은 행까지 세면 발사 알림(3)
    뒤의 막힘·결정(4) 배너가 소리만 난 알림에 묻힌다 — 같거나 낮은 것만 앞의 것에 묶인다. 통지는 `phone_notice=send` 일 때 닿아도 세지 않는다 — 머지 완료 통보가 같은
    이슈의 결정 요청을 삼키면 사람이 할 일이 폰에 안 온다. `watch_fail`(장애는 건마다 다른 점검이다)·긴급·통지는
    몰림에 걸지 않고, 키가 없는 알림(이슈도 없고 `other` 도 아니거나 주소가 빈 `other`)도 안 건다 — 빈 값끼리
    묶으면 무관한 둘이 서로를 삼킨다."""
    # 완료 리포트(`report_done`)는 다른 종류를 삼키지 않는다 — 세션은 리포트 링크를 먼저 보내고 몇 초 뒤 같은
    # 이슈의 「봐 달라」(`report_ask`)를 보낸다. 끝났다는 소식이 할 일을 접으면 사람에게 할 일이 안 온다.
    if kind == "watch_fail" or prio >= URGENT or is_notice(kind):
        return False
    if issue_id is not None:
        col, key = "issue_id", issue_id
    elif kind in _URL_KEYED and url:
        col, key = "url", url
    else:
        return False
    since = (datetime.datetime.fromisoformat(at)
             - datetime.timedelta(minutes=BURST_MIN)).isoformat(timespec="seconds")
    return conn.execute(
        f"SELECT 1 FROM notification WHERE sent=1 AND at>=? AND {col}=? AND prio>=?"
        f" AND kind NOT IN ({_CLASS_PH}) AND (kind<>'report_done' OR ?='report_done') LIMIT 1",
        (since, key, prio, *NOTICE_KINDS, kind)).fetchone() is not None


# 이슈가 없을 때 주소로 몰림을 거는 종류 — 세션이 보내는 링크 알림들(`bin/notify`). 같은 리포트 주소를 두 번
# 보내는 일이 이 종류들에만 있다.
_URL_KEYED = ("other", "report_done", "report_ask")


def _decision_unseen(conn, issue_id, at):
    """그 이슈에 `at` 전에 폰에 갔는데(`notified_at`) 아직 답이 없는 열린 결정이 있나(이슈 #1334).

    지금 보내려는 결정은 아직 `notified_at` 이 비어 있어 스스로를 세지 않는다. `answered_at > at` 은 원장을 다시
    흘려 재는 자리(그때는 열려 있던 결정)를 위한 것이고, 라이브에서는 늘 거짓이라 `state='open'` 만 남는다."""
    if issue_id is None:
        return False
    return conn.execute(
        "SELECT 1 FROM issue_decision WHERE issue_id=? AND notified_at IS NOT NULL AND notified_at<?"
        " AND (state='open' OR answered_at>?) LIMIT 1", (issue_id, at, at)).fetchone() is not None


def _backoff(conn, kind, title, prio, at, issue_id=None):
    """재알림 간격에 걸리나(이슈 #1321) — `BACKOFF_KINDS` 의 알림이 같은 날 같은 제목으로 이미 폰에 닿은 횟수가
    k 면, k 번째 간격(`BACKOFF_MIN[k-1]`)이 마지막으로 닿은 때부터 안 지났으면 걸린다. k 가 간격 수를 넘으면 그날은
    늘 걸린다.

    **닿은 행(sent=1)만 센다** — `_burst` 와 같은 이유다. 조용시간·몰림에 막힌 행까지 세면 아무것도 안 닿았는데
    간격이 늘어 그날 끝내 폰에 안 온다. 긴급(`URGENT`)은 걸지 않는다."""
    if kind not in BACKOFF_KINDS or prio >= URGENT:
        return False
    if kind == "decision" and not _decision_unseen(conn, issue_id, at):
        return False
    day = at[:10]
    row = conn.execute(
        "SELECT COUNT(*) n, MAX(at) last FROM notification WHERE sent=1 AND kind=? AND title=?"
        " AND substr(at,1,10)=?", (kind, title, day)).fetchone()
    n, last = row[0], row[1]
    if not n:
        return False
    if n > len(BACKOFF_MIN):
        return True
    gap = (datetime.datetime.fromisoformat(at)
           - datetime.datetime.fromisoformat(last)).total_seconds() / 60
    return gap < BACKOFF_MIN[n - 1]


SUPPRESS_REASONS = ("superseded",)   # 호출부가 스스로 판단해 접는 사유

# 보내지 않았어도 「알렸다」(True)로 치는 사유 — 같은 이슈·같은 제목 알림이 이미 닿아 사람이 보러 온다.
# False 면 `pushed` 일 때만 알림 시각을 찍는 호출부(결정 깨우기)가 tick 마다 다시 보낸다.
QUIET_OK = ("burst", "backoff")


# ── 발송처 자리(⑩) ────────────────────────────────────────────────────────
_SINKS = {"discord": sinks.discord_send}      # 이름 → send(note) -> bool


def register_sinks(pairs):
    """`(이름, send)` 묶음을 전부 검사한 뒤 한꺼번에 넣는다 — 하나라도 안 되면 하나도 안 넣는다.
    묶음 안에서 이름이 겹치거나, 이미 있는 이름을 다른 함수로 넣으면 ValueError."""
    pairs = list(pairs)
    seen = set()
    for name, send in pairs:
        if name in seen:
            raise ValueError(f"발송처 이름 겹침: {name}")
        seen.add(name)
        if name in _SINKS and _SINKS[name] is not send:
            raise ValueError(f"발송처 이름 겹침: {name}")
    _SINKS.update(pairs)


def register_sink(name, send):
    """플러그인이 발송처를 하나 더 등록한다(`ntfy`). 같은 이름을 다른 함수로 다시 넣으면 거절."""
    register_sinks([(name, send)])


def sink(name):
    """등록된 발송처 함수. 없으면 None — 호출자가 「없으면 건너뛴다」를 스스로 쓴다."""
    return _SINKS.get(name)


# 거두기 함수 자리(이슈 #2354) — 발송처 이름 → clear(seq) -> bool. 해소된 알림을 폰 알림판에서 치운다
# (`retract.sweep`). 발송처와 같은 플러그인이 같은 이름으로 넣는다(`plugin_registry.Reg.sink_clear`).
_CLEARERS = {}


def register_clearers(pairs):
    """`(이름, clear)` 묶음을 `register_sinks` 와 같은 규칙으로 넣는다 — 전부 검사한 뒤 한꺼번에, 묶음 안 겹침이나
    이미 있는 이름을 다른 함수로 넣으면 ValueError 이고 하나도 안 넣는다."""
    pairs = list(pairs)
    seen = set()
    for name, fn in pairs:
        if name in seen or (name in _CLEARERS and _CLEARERS[name] is not fn):
            raise ValueError(f"거두기 함수 이름 겹침: {name}")
        seen.add(name)
    _CLEARERS.update(pairs)


def clearer(name):
    """그 발송처의 거두기 함수. 없으면 None — 거둘 길이 없는 발송처(discord)는 건너뛴다."""
    return _CLEARERS.get(name)


# 해소 판정 자리(이슈 #2355) — dedup 접두 → fn(row, now) -> bool. 판정 재료를 플러그인만 아는 알림(Claude 로그인
# 만료·마감 임박)의 해소를 그 플러그인이 판정한다(`plugin_registry.Reg.notify_resolver`). `retract.resolved` 가 먼저 부른다.
_RESOLVERS = {}


def check_resolvers(pairs):
    """`register_resolvers` 의 검사만 — 넣지 않는다. 묶음 안 겹침이나 이미 있는 접두를 다른 함수로 넣으면 ValueError.
    플러그인 적재가 발송처를 넣기 전에 불러, 접두가 겹친 플러그인의 발송처가 남지 않게 한다."""
    seen = set()
    for prefix, fn in pairs:
        if prefix in seen or (prefix in _RESOLVERS and _RESOLVERS[prefix] is not fn):
            raise ValueError(f"해소 판정 접두 겹침: {prefix}")
        seen.add(prefix)


def register_resolvers(pairs):
    """`(접두, fn)` 묶음을 `register_sinks` 와 같은 규칙으로 넣는다 — 전부 검사한 뒤 한꺼번에(`check_resolvers`),
    걸리면 ValueError 이고 하나도 안 넣는다."""
    pairs = list(pairs)
    check_resolvers(pairs)
    _RESOLVERS.update(pairs)


def resolver_for(dedup):
    """dedup 에 맞는 해소 판정 함수 — 맞는 접두가 여럿이면 가장 긴 것. 없거나 빈 dedup 이면 None."""
    if not dedup:
        return None
    hits = [p for p in _RESOLVERS if dedup.startswith(p)]
    return _RESOLVERS[max(hits, key=len)] if hits else None


def enabled_sinks(env=None):
    raw = (env if env is not None else os.environ).get("WATCHDOG_NOTIFY_SINKS", config.NOTIFY_SINKS)
    return [n.strip() for n in raw.split(",") if n.strip()]


_SINKS_LOADED = False     # 콘솔 밖 프로세스가 플러그인 발송처를 지연 등록했나(프로세스당 한 번)


def _load_plugin_sinks():
    """켠 발송처가 표에 없을 때 한 번만 플러그인 발송처를 싣는다. 실패는 삼킨다 — 발송은 안 막힌다.

    콘솔은 시작할 때 `plugin_registry.load_all` 이 등록하므로 여기는 안 탄다. batch·merge-worker·
    remind·calsync·watch 같은 별도 프로세스가 이 길로 `ntfy` 를 얻는다(순환 import 를 피해 함수 안에서)."""
    global _SINKS_LOADED
    if _SINKS_LOADED:
        return
    _SINKS_LOADED = True
    try:
        import plugin_registry
        plugin_registry.load_sinks()
    except Exception as e:  # noqa: BLE001
        print(f"[notify] 플러그인 발송처 지연 등록 실패: {e}", file=sys.stderr)


def preload_sinks():
    """켠 발송처가 표에 없으면 **지금** 플러그인 발송처를 싣는다(이슈 #2378) — 지연 등록을 진입 때로 당긴다.

    지연 등록은 첫 발송 때 플러그인 `plugin.py` 를 디스크에서 읽어 이미 실린 `plugin_registry.Reg` 에 넣는다. 그 사이에
    배포가 파일을 덮으면 새 플러그인이 옛 `Reg` 를 만나 등록이 깨지고 그 프로세스는 끝까지 발송처를 잃는다(2026-12-04
    머지 워커: 자기 배포 뒤 `'Reg' object has no attribute 'sink_clear'` → 「등록 안 된 발송처: ntfy」). 배포를 거칠 수
    있는 프로세스(머지 워커)는 진입점에서 이걸 불러, 실린 모듈과 같은 판의 플러그인을 쥔 채 일한다."""
    if any(n not in _SINKS for n in enabled_sinks()):
        _load_plugin_sinks()


# 발송 실패 사유가 note 에 실려 돌아오는 키(이슈 #1108). `_dispatch` 는 계약상 bool 만
# 돌려준다 — 테스트 수십 곳이 `lambda note: True/False` 로 바꿔 끼우므로 반환 모양을 바꿀 수
# 없다. 그래서 진짜 `_dispatch` 는 실패로 끝날 때만, **모든 발송처를 돈 뒤에** 이 키에 첫 사유를
# 적는다(발송처는 이 키를 못 본다). 가짜가 이 키 없이 False 를 내면 `NO_REASON` 이 원장에 간다.
ERR_KEY = "_send_error"
NO_REASON = "발송 실패(사유를 못 받았다)"
NO_SINK = "켠 발송처가 없다"
_ERR_MAX = 200


# 사유 글에서 가릴 주소 셋(웹훅 URL 은 그 자체가 비밀값이다). ① scheme 이 붙은 주소 ② scheme 없이도 웹훅 경로
# 조각(`webhooks/`)이 든 덩이 ③ 따옴표에 싸인 「호스트/경로」 꼴(ValueError·InvalidURL 이 repr 로 싣는 꼴).
_ADDR_RX = (
    re.compile(r"\w+://\S+"),
    re.compile(r"\S*webhooks?/\S*", re.I),
    re.compile(r"(['\"])(?:[\w-]+\.)+[\w-]+(?::\d+)?/[^'\"]*\1"),
)


def _clip(text):
    """사유 한 줄 — 주소(위 `_ADDR_RX`)는 지우고 줄바꿈을 접고 자른다."""
    text = str(text)
    for rx in _ADDR_RX:
        text = rx.sub("<주소>", text)
    return " ".join(text.split())[:_ERR_MAX]


def _sink_fail(name):
    """발송처가 False 를 냈을 때의 사유. discord 는 가장 흔한 원인(웹훅 파일 없음)을 따로 말한다."""
    if name == "discord" and sinks.read_webhook() is None:
        return "discord: 웹훅 파일이 없다"
    return f"{name}: 발송 실패"


def _dispatch(note):
    """켠 발송처 모두에 보낸다. 하나라도 성공이면 True(sent=1). 테스트는 이 함수를 바꾼다.

    실패로 끝나면 첫 사유를 `note[ERR_KEY]` 에 적는다(위 `ERR_KEY` 주석)."""
    ok, first = False, ""
    names = enabled_sinks()
    if not names:
        first = NO_SINK
    for name in names:
        fn = _SINKS.get(name)
        if fn is None and not _SINKS_LOADED:
            _load_plugin_sinks()
            fn = _SINKS.get(name)
        if fn is None:
            print(f"[notify] 켠 발송처가 등록돼 있지 않다: {name}", file=sys.stderr)
            first = first or f"등록 안 된 발송처: {name}"
            continue
        try:
            sent = bool(fn(note))
        except Exception as e:  # noqa: BLE001 — 발송 실패가 본업을 막으면 안 된다
            reason = _clip(f"{name}: {type(e).__name__}: {e}")
            print(f"[notify] 발송 실패 — {reason}", file=sys.stderr)
            first = first or reason
            continue
        ok = sent or ok
        if not sent:
            first = first or _sink_fail(name)
    if not ok:
        note[ERR_KEY] = first or NO_REASON
    return ok


def emit(kind, title, **kw):
    """알림 1건. 반환값은 **알렸나**(막혔거나 실패면 False).

    한 갈래만 보내지 않고도 True 다 — 몰림(`burst`, 이슈 #1231)은 같은 이슈 알림이 방금 닿아 사람이 이미
    보러 오므로 「알렸다」로 친다(`emit_detail` 머리말). 그래서 True 가 곧 「이번 것이 폰에 갔다」는 아니다.

    '막혔다'와 '실패했다'를 갈라야 하는 호출부는 `emit_detail()` 을 써라 —
    둘을 False 하나로 뭉치면 재시도 루프가 헛돌고, 사람이 끈 알림이 장애로
    둔갑한다(2026-08-21 독립 리뷰 I1·I2)."""
    return emit_detail(kind, title, **kw)[0]


def emit_detail(kind, title, *, body="", url="", prio=3, issue_id=None,
                dedup="", tags=None, actions=None, suppress="",
                now=None, conn=None, dedup_sent_only=False, to=None, burst=True,
                backoff=True, refs=None):
    """(발송했나, 게이트 사유) — 사유가 빈 문자열이면 게이트는 통과한 것이다.

    발송은 `_dispatch` 가 켠 발송처 모두에 note(여섯 키)를 넘겨 한다. 발송처 고유
    payload 가 필요한 호출자는 `sink(이름)` 으로 그 발송처 함수를 직접 부른다.

    `actions` 는 알림 단추 목록(ntfy 액션 꼴 dict — home 인프라 감시의 복구 단추)이다. 주면(빈 목록 포함) note 의
    `"actions"` 키로 실린다 — ntfy 는 그 단추만 싣고(빈 목록이면 단추 없음), 다른 발송처는
    무시한다. 원장 행에는 들어가지 않는다. 빈 목록도 「단추 없음」이라는 뜻이라 `is not None` 으로 가른다.

    suppress 는 **호출부가 스스로 접는 사유**다(예: 완주 알림이 대신 갔다).
    보내지 않되 원장엔 그 사유로 남긴다 — "왜 안 왔나"의 답이 화면에 있어야 한다.

    `dedup_sent_only=True` 는 dedup 판정을 sent=1 행만으로 좁힌다 — 조용시간·
    음소거로 게이트만 된 이전 시도는 '이미 도착'으로 안 친다. 기본은 False 라
    다른 호출부는 바이트 하나 안 바뀐다(브리핑만 켠다, G1 I-2).

    **종류별 받는 방식**(이슈 #1236, 개인 모드만)은 `deliver_of` 가 정한다 — `off` 는 사유 `mute`, `digest` 는 아래
    `notice`, `banner`·`sound` 는 보내는 note 의 중요도만 4·3 으로 바꾼다. 원장 행의 중요도는 호출부가 준 값
    그대로고, 조용시간 관통·최소 중요도·몰림 비교도 그 값으로 잰다 — 받는 방식은 「어떻게 울리나」지 「얼마나
    급한가」가 아니다.

    **폰 발송 거르기 둘**(이슈 #1231, 개인 모드만): 순서는 suppress·gate_of → dedup → `notice` → `burst` 다.
    - `notice`: 받는 방식이 낮 묶음(`digest`)인 종류는 보내지 않는다 — `(False, "notice")`. 기본으로는 통지
      종류(`NOTICE_KINDS`)가 설정 `notify.phone_notice` 가 `send` 가 아닐 때 그렇다. 낮 묶음(`notice_digest`)이
      이 사유의 행을 센다.
    - `burst`: 같은 이슈의 같거나 높은 중요도 알림이 `BURST_MIN` 분 안에 이미 닿았으면 보내지 않는다(`_burst`) — 반환은
      **`(True, "burst")`** 다. 방금 닿은 알림으로 사람은 그 이슈를 이미 보러 오므로 「알렸다」로 친다. False 면
      `pushed` 일 때만 알림 시각을 찍는 호출부(결정 깨우기 `issues.py`·`batch.py`)가 그 결정을 영영 「알림 감」으로
      못 넘긴다.
    둘 다 원장 행의 `gate` 칸에 그 사유로 남는다. `burst=False` 는 몰림을 건너뛴다 — 바로 앞 알림과 같은 이슈지만
    다른 소식을 하는 호출부(push 재개 예약 끔, 이슈 #1321)만 쓴다.
    - `backoff`(이슈 #1321): 발사 차단이 같은 날 같은 제목으로 이미 닿았으면 간격(`BACKOFF_MIN`)을 늘린다
      (`_backoff`). 반환은 `burst` 와 같은 이유로 **`(True, "backoff")`** 다. 순서는 `burst` 뒤다. 결정은 그 이슈에 안 본
      결정이 남았을 때만 건다(이슈 #1334). `backoff=False` 는 간격을 건너뛴다 — 확정 예고처럼 그 알림이 기한 직전의
      마지막 기회인 호출부만 쓴다.

    `refs` 는 해소 판정 근거 dict(이슈 #2355) — 원장 `refs` 칸에 JSON 글로 적힌다(게이트에 막힌 행도). 해소된 알림
    거두기(`retract.resolved`)가 읽는다. 발송 note 에는 안 실린다.

    `conn=` 을 넘길 땐 **열린 트랜잭션이 없어야 한다.** 적재가 그 연결에
    commit 을 치므로, 부르는 쪽이 쓰다 만 트랜잭션이 함께 커밋된다.

    **팀 모드**(이슈 #1157 P3, 룰링 R22)는 알림 한 건이 원장 한 행이다(목록은 모두가 공유하고 읽음만 사람마다
    갈린다). 받는 사람은 **발송만** 가른다 — 사람마다 그 사람 설정으로 거르고(조용한 시간·음소거·최소 중요도)
    그 사람 웹훅으로 보내며, 사람별 결과는 그 한 행의 `sent`·`gate`·`send_error` 에 접어 적는다(`_emit_team`).
    받는 사람은 `recipients` 가 팀 설정 `notify.route` 로 정하고, `to=` 가 있으면(사람 id 목록) 그 사람들에게만 간다.
    개인 모드는 `to` 를 무시하고 아래 길 그대로다."""
    at = now or _now()
    if kind not in KINDS:
        print(f"[notify] 모르는 종류 {kind!r} — other 로 강등", file=sys.stderr)
        kind = "other"
    if suppress and suppress not in SUPPRESS_REASONS:
        print(f"[notify] 모르는 억제 사유 {suppress!r} — 무시", file=sys.stderr)
        suppress = ""
    refs = _refs_text(refs)
    if config.is_team():
        return _emit_team(at, kind, title, body, url, prio, issue_id, dedup, tags, actions,
                          suppress, conn, dedup_sent_only, to, refs)
    gate, nid, mode = "", None, ""
    try:
        own = conn is None
        c = conn or tracker.connect()
        try:
            # 게이트 사유가 dedup 을 이긴다 — 음소거한 종류의 두 번째 발생이
            # 화면에 "중복"으로 뜨면 사람이 엉뚱한 설정을 고친다.
            pref = load_pref(c)
            mode = deliver_of(kind, pref)
            # 음소거는 `deliver_of` 가 이미 읽었다(`off`) — gate_of 에는 빈 목록을 넘겨 명시한 받는 방식이 옛
            # `mute_kinds` 를 이기게 한다. 설정이 없으면 `off` ⇔ 음소거라 사유·순서가 옛것 그대로다.
            gate = suppress or ("mute" if mode == "off" else
                                gate_of(kind, prio, at[11:16], dict(pref, mute_kinds=())))
            if not gate and _seen(c, dedup, at, sent_only=dedup_sent_only):
                gate = "dedup"
            if not gate and mode == "digest":
                gate = "notice"
            if not gate and burst and _burst(c, kind, prio, issue_id, url, at):
                gate = "burst"
            if not gate and backoff and _backoff(c, kind, title, prio, at, issue_id):
                gate = "backoff"
            nid = _store(c, at, kind, title, body, url, prio, issue_id, dedup,
                         gate, refs=refs)
        finally:
            if own:
                c.close()
    except Exception as e:  # noqa: BLE001 — 원장 실패가 알림을 끊으면 안 된다
        print(f"[notify] 원장 적재 실패(발송은 계속): {e}", file=sys.stderr)
    if gate in QUIET_OK:
        return True, gate
    if gate:
        return False, gate
    note = {"kind": kind, "title": title, "body": body, "url": url,
            "prio": _deliver_prio(mode, prio), "tags": list(tags or [])}
    if actions is not None:
        note["actions"] = list(actions)
    return _send_row(conn, nid, note), ""


# ── 팀 모드: 받는 사람·사람별 발송(이슈 #1157 P3) ─────────────────────────────
NO_WEBHOOK = "발송처 없음"            # 그 사람이 웹훅을 안 정했다 — 알림함에만 남는다
SEND_FAILED = "발송 실패"             # 웹훅은 있는데 못 보냈다
NO_RECIPIENT = "받는 사람이 없다"
_GATE_WORD = {"quiet": "조용시간", "mute": "음소거", "minprio": "중요도 미달", "superseded": "완주 알림 대체"}


def recipients(conn, issue_id=None):
    """팀 모드 알림을 받을 사람 id 목록(꺼지지 않은 사람만). 규칙은 팀 설정 `notify.route` 가 정한다.

    - `all`: 꺼지지 않은 모든 사람.
    - `routed`(기본): 이슈에 걸린 알림은 ① 그 이슈의 마지막 세션을 시킨 사람 ② 없으면 담당 사람(`owner_user`)
      ③ 둘 다 없으면 관리자 전원. 이슈 없는 알림(배치·유지관리)은 관리자 전원.
    그 사람이 꺼졌으면 「없다」로 보고 다음 규칙으로 내려간다."""
    live = {r["id"]: r for r in people.list_people(conn, include_disabled=False)}
    if tracker.setting_get(conn, "notify.route", "routed") == "all":
        return list(live)
    admins = [uid for uid, r in live.items() if people.is_admin(r)]
    if issue_id is None:
        return admins
    r = conn.execute("SELECT user_id FROM issue_session WHERE issue_id=? ORDER BY id DESC LIMIT 1",
                     (issue_id,)).fetchone()
    if r and r["user_id"] in live:
        return [r["user_id"]]
    r = conn.execute("SELECT owner_user FROM issue WHERE id=?", (issue_id,)).fetchone()
    if r and r["owner_user"] in live:
        return [r["owner_user"]]
    return admins


def _dispatch_person(note, webhook):
    """한 사람의 웹훅으로 보낸다. 팀 채널은 없다(결정 U5) — `enabled_sinks` 도 안 본다(ntfy 는 개인 모드 전용).
    테스트는 이 함수나 `sinks.discord_send` 를 바꾼다."""
    try:
        return bool(sinks.discord_send(note, webhook=webhook))
    except Exception as e:  # noqa: BLE001 — 발송 실패가 본업을 막으면 안 된다
        print(f"[notify] 발송 실패 — {_clip(f'discord: {type(e).__name__}: {e}')}", file=sys.stderr)
        return False


def _fold_outcomes(failed, no_hook, gated):
    """사람별 못 받은 사정을 `send_error` 한 줄로 접는다 — `사유: 이름, 이름; 사유: 이름`. 이름은 GitHub 아이디라
    쉼표·세미콜론이 안 든다(`held_for` 가 되읽는다). 사유가 `발송 실패` 인 묶음이 있어야 화면 띠가 서고
    (`sink_health`), 웹훅이 없거나 조용한 시간이라 안 간 것은 띠를 세우지 않는다."""
    groups = []
    if failed:
        groups.append(f"{SEND_FAILED}: " + ", ".join(failed))
    if no_hook:
        groups.append(f"{NO_WEBHOOK}: " + ", ".join(no_hook))
    for word, names in gated.items():
        groups.append(f"{word}: " + ", ".join(names))
    return "; ".join(groups)


def held_for(conn, uid, word, since):
    """`since` 이후 원장에서 이 사람이 `word`(예: 조용시간) 사유로 못 받은 알림 수 — `send_error` 의 묶음을 되읽는다.
    조용한 시간 묶음(`tick.check_quiet_release`)이 쓴다."""
    row = people.get(conn, uid)
    if row is None or not row["github_login"]:
        return 0
    n = 0
    for (err,) in conn.execute("SELECT send_error FROM notification WHERE at>=? AND send_error LIKE ?",
                               (since, f"%{word}%")):
        for group in err.split("; "):
            label, _, who = group.partition(": ")
            if label == word and row["github_login"] in who.split(", "):
                n += 1
                break
    return n


def _emit_team(at, kind, title, body, url, prio, issue_id, dedup, tags, actions, suppress,
               conn, dedup_sent_only, to, refs=""):
    """알림 한 건 = 원장 한 행(R22). 받는 사람마다 (거르기 → 웹훅 발송)을 하고 결과를 그 행에 접는다.

    - `gate`: 받는 사람 **모두** 거르면 첫 사람의 사유, 팀 전체 dedup 이면 `dedup`, 그 밖은 빈 값.
    - `sent`: 한 사람이라도 보냈으면 1.
    - `send_error`: 못 받은 사람의 사정(`_fold_outcomes`) — 거른 사람·웹훅 없는 사람·못 보낸 사람.
    - `user_id`: 받는 사람이 정확히 한 명일 때 그 사람, 아니면 NULL.
    돌려주는 값은 `emit_detail` 과 같은 `(알렸나, 게이트 사유)` — 팀 모드의 「알렸나」는 **사건이 공유 목록에 기록됐고
    웹훅 발송이 실패하지 않았다**는 뜻이다. 웹훅이 없는 사람뿐이어서 아무도 push 를 못 받은 것(알림함에만 남음)도
    True 다 — 주기 호출부(묵은 결정 깨우기 등)가 그것을 「알렸다」로 보아 `notified_at` 을 찍고 틱마다 다시 내지
    않는다. False 는 전원 거름(게이트)·팀 전체 dedup·웹훅이 있는데 아무도 못 받음(다시 시도할 일)뿐이다.
    dedup 은 사람이 아니라 사건 단위고, 같은 사건의 두 번째부터는 행을 더 만들지 않는다."""
    nid, plan, gate = None, [], ""
    try:
        own = conn is None
        c = conn or tracker.connect()
        try:
            uids = list(to) if to is not None else recipients(c, issue_id)
            for uid in uids:
                g = suppress or gate_of(kind, prio, at[11:16], load_pref(c, uid))
                row = people.get(c, uid)
                name = (row["github_login"] if row else "") or f"#{uid}"
                hook = "" if g else people.pref_get(c, "notify.discord_webhook", uid, "")
                plan.append((uid, name, g, hook))
            if uids and all(p[2] for p in plan):
                gate = plan[0][2]
            elif _seen(c, dedup, at, sent_only=dedup_sent_only):
                gate = "dedup"
            gated = {}
            for _uid, name, g, _h in plan:
                if g and gate != "dedup":
                    gated.setdefault(_GATE_WORD.get(g, g), []).append(name)
            err = NO_RECIPIENT if not uids else _fold_outcomes([], [], gated)
            if gate != "dedup":                  # 같은 사건의 행이 이미 있다 — 틱마다 한 행씩 쌓지 않는다
                nid = _store(c, at, kind, title, body, url, prio, issue_id, dedup, gate,
                             user_id=uids[0] if len(uids) == 1 else None, refs=refs)
                if err:
                    c.execute("UPDATE notification SET send_error=? WHERE id=?", (err, nid))
                    c.commit()
        finally:
            if own:
                c.close()
    except Exception as e:  # noqa: BLE001 — 원장 실패가 알림을 끊으면 안 된다
        print(f"[notify] 원장 적재 실패(발송은 계속): {e}", file=sys.stderr)
    if gate:
        return False, gate
    note = {"kind": kind, "title": title, "body": body, "url": url,
            "prio": prio, "tags": list(tags or [])}
    if actions is not None:
        note["actions"] = list(actions)
    failed, no_hook, gated, sent_any = [], [], {}, False
    for _uid, name, g, hook in plan:
        if g:
            gated.setdefault(_GATE_WORD.get(g, g), []).append(name)
        elif not hook:
            no_hook.append(name)
        elif _dispatch_person(dict(note), hook):
            sent_any = True
        else:
            failed.append(name)
    if sent_any:
        _mark_sent(conn, nid)
    if not plan:
        return True, ""                  # 받을 사람이 없어도 사건은 공유 목록에 기록됐다
    _update_row(conn, nid, "UPDATE notification SET send_error=? WHERE id=?",
                (_fold_outcomes(failed, no_hook, gated),), "발송 결과 기록")
    return sent_any or not failed, ""


def _send_row(conn, nid, note):
    """적재된 행 하나를 발송하고 결과를 그 행에 적는다 — 성공이면 sent=1, 실패면 첫 사유.

    행 번호가 있으면 note 에 표지 `seq`(`n<행 id>`)를 싣는다(이슈 #2354) — ntfy 발송처가 `sequence_id` 로 옮겨,
    해소된 뒤 거두기(`retract.sweep`)가 같은 값으로 그 알림을 가리킨다. 다른 발송처는 모르는 키를 무시한다."""
    if nid is not None:
        note["seq"] = f"n{nid}"
    ok = _dispatch(note)
    if ok:
        _mark_sent(conn, nid)
    else:
        _mark_unsent(conn, nid, note.get(ERR_KEY) or NO_REASON)
    return ok


def _update_row(conn, nid, sql, args, what):
    """적재가 실패해 nid 가 없으면 조용히 지나간다(발송은 이미 시도했다)."""
    if nid is None:
        return
    try:
        own = conn is None
        c = conn or tracker.connect()
        try:
            c.execute(sql, (*args, nid))
            c.commit()
        finally:
            if own:
                c.close()
    except Exception as e:  # noqa: BLE001
        print(f"[notify] {what} 실패: {e}", file=sys.stderr)


def _mark_sent(conn, nid):
    _update_row(conn, nid, "UPDATE notification SET sent=1 WHERE id=?", (), "발송 표시")


def _mark_unsent(conn, nid, reason):
    """발송 실패 사유를 남긴다(이슈 #1108) — 화면 머리 경고 띠(`sink_health`)가 읽는다."""
    _update_row(conn, nid, "UPDATE notification SET send_error=? WHERE id=?",
                (_clip(reason),), "실패 사유 기록")


# ── 시험 알림과 경고 띠(이슈 #1108, 결정 1103.11) ─────────────────────────────
TEST_TITLE = "관제소 시험 알림"


def send_test(*, now=None, conn=None):
    """(보냈나, 실패 사유) — 게이트(조용시간·음소거·최소 중요도·dedup)를 타지 않는 시험 알림 1건.

    `bin/notify --test`(곧 `bin/install` 8단계)가 「발송처가 실제로 닿나」를 재는 자리라,
    사람이 정한 게이트가 막으면 재는 의미가 없다. 원장에는 보통 알림처럼 남는다(gate='')."""
    import socket
    at = now or _now()
    body = f"{socket.gethostname()} 의 관제소가 보낸 시험 알림이다. 이 글이 보이면 알림이 닿는다."
    nid = None
    try:
        own = conn is None
        c = conn or tracker.connect()
        try:
            nid = _store(c, at, "other", TEST_TITLE, body, "", 3, None, "", "")
        finally:
            if own:
                c.close()
    except Exception as e:  # noqa: BLE001 — 원장 실패가 시험 발송을 막으면 안 된다
        print(f"[notify] 원장 적재 실패(발송은 계속): {e}", file=sys.stderr)
    note = {"kind": "other", "title": TEST_TITLE, "body": body, "url": "",
            "prio": 3, "tags": []}
    ok = _send_row(conn, nid, note)
    return ok, "" if ok else (note.get(ERR_KEY) or NO_REASON)


def working_sinks():
    """(동작할 발송처 이름, 동작 못 할 이유) — 켠 것 중 등록됐고, discord 면 웹훅 파일이 있는 것.

    「동작한다」는 보낼 길이 있다는 뜻이지 보내 봤다는 뜻이 아니다 — 실제로 닿는지는
    `send_test` 가 잰다. 플러그인 발송처 지연 등록은 `_dispatch` 와 같은 길로 탄다."""
    if config.is_team():
        return ["discord"], []         # 팀 모드는 사람마다 웹훅이다 — 파일 하나의 유무로 잴 수 없다
    names = enabled_sinks()
    if any(n not in _SINKS for n in names) and not _SINKS_LOADED:
        _load_plugin_sinks()
    ok, why = [], []
    for n in names:
        if n not in _SINKS:
            why.append(f"등록 안 된 발송처: {n}")
        elif n == "discord" and sinks.read_webhook() is None:
            why.append("discord: 웹훅 파일이 없다")
        else:
            ok.append(n)
    return ok, why


def sink_health(conn, now=None):
    """화면 머리 경고 띠의 상태. 정상이면 None, 아니면 {"why", "count", "first"}.

    조건은 둘이다(결정 1103.11). ① 동작할 발송처가 0(`why="no_sink"`) ② 최근 24시간에
    게이트를 지났는데 못 보낸 행(`sent=0 AND gate=''`)이 1건 이상(`why="send_failed"`,
    `first` 는 가장 최근 행의 사유) — 혼자 모드는 마지막 발송 성공 **뒤**의 행만 센다(이슈 #2378, 회복한 일시 실패). **게이트에 막힌 행(조용시간·dedup·superseded·음소거)도
    sent=0 이라** `gate=''` 를 빼면 사용자 화면에 늘 띠가 선다(#1108 Task 0 실측: 하루 73건).

    모든 화면 렌더마다 부르므로 질의는 `idx_noti_at` 를 탄다(24시간 창만 읽는다). 사유는 센 수가 0 이
    아닐 때만 한 번 더 묻는다 — 정상인 화면은 질의 하나다. 무엇이 터져도 화면으로 흘리지 않는다 — 띠 없이
    stderr 한 줄."""
    try:
        ok, why = working_sinks()
        if not ok:
            return {"why": "no_sink", "count": 0, "first": "; ".join(why) or NO_SINK}
        at = now or _now()
        since = (datetime.datetime.fromisoformat(at)
                 - datetime.timedelta(hours=24)).isoformat(timespec="seconds")
        cond, args = "FROM notification WHERE at>=? AND sent=0 AND gate=''", (since,)
        if config.is_team():
            # 팀 모드: 웹훅이 없거나 조용한 시간이라 안 간 것은 사람의 사정이지 고장이 아니다 — 실제로 보내다 못 보낸
            # 묶음(`발송 실패`)이 있는 행만 센다(`_fold_outcomes`).
            cond += f" AND send_error LIKE '%{SEND_FAILED}%'"
        n = conn.execute(f"SELECT COUNT(*) {cond}", args).fetchone()[0]
        if not n:
            return None
        if not config.is_team():
            # 회복한 실패는 세지 않는다(이슈 #2378) — 그 뒤에 한 건이라도 나갔으면 발송 길은 산 것이다. 이 띠는 「지금
            # 알림이 안 나간다」를 알리는 자리라, 일시 실패 한 건(배포 중 판 엇갈림)이 하루 내내 화면 머리에 서면 안 된다.
            # 못 나간 그 행은 알림함·`/notifications` 원장에 남는다. 팀 모드는 사람마다 발송처라 한 사람의 성공이 다른
            # 사람의 회복이 아니다 — 거기는 그대로 센다. 실패가 있을 때만 묻는다 — 정상 화면은 질의 하나 그대로다.
            ok_row = conn.execute("SELECT at, id FROM notification WHERE at>=? AND sent=1 "
                                  "ORDER BY at DESC, id DESC LIMIT 1", (since,)).fetchone()
            if ok_row:
                cond += " AND (at>? OR (at=? AND id>?))"
                args += (ok_row[0], ok_row[0], ok_row[1])
                n = conn.execute(f"SELECT COUNT(*) {cond}", args).fetchone()[0]
                if not n:
                    return None
        # 「가장 최근」은 시각 순이다 — `ORDER BY id` 면 플래너가 rowid 를 거꾸로 훑어 창 밖까지 읽는다.
        r = conn.execute(f"SELECT send_error {cond} ORDER BY at DESC, id DESC LIMIT 1", args).fetchone()
        return {"why": "send_failed", "count": int(n), "first": (r and r[0]) or NO_REASON}
    except Exception as e:  # noqa: BLE001 — 띠 하나 때문에 화면이 죽으면 안 된다
        print(f"[notify] 발송 상태를 못 쟀다(띠 생략): {e}", file=sys.stderr)
        return None


def prune(conn, days=KEEP_DAYS, now=None):
    """보존 초과 삭제. 읽음 여부와 무관하다 — 미확인을 남기면 알림함이 못 쓰게
    된다(1차 전달은 폰 ntfy 고, 여기는 놓친 것을 되찾는 자리다). 지워진 알림의
    읽음 행(`notification_read`)도 같이 치운다."""
    at = now or _now()
    cut = (datetime.datetime.fromisoformat(at)
           - datetime.timedelta(days=days)).isoformat(timespec="seconds")
    cur = conn.execute("DELETE FROM notification WHERE at<?", (cut,))
    conn.execute("DELETE FROM notification_read WHERE notification_id NOT IN (SELECT id FROM notification)")
    conn.commit()
    return cur.rowcount


def is_notice(kind):
    """통지인가. 목록 밖은 전부 요구다 — 모르는 종류는 사람을 부른다."""
    return kind in NOTICE_KINDS


_CLASS_PH = ",".join("?" * len(NOTICE_KINDS))


def _class_where(notice):
    """`kind IN/NOT IN (…)` — 갈래의 **유일한** SQL 정의다.

    배지(today)와 알림함(notifications)이 각자 자기 SQL 로 세면 "미확인 요구
    304건"인데 목록엔 292건이 서는 어긋남이 난다. 인자는 NOTICE_KINDS 를
    그대로 넘겨라. 요구를 `IN (요구목록)` 으로 뒤집어 적지 마라 — 그러면 목록
    밖 종류가 배지에서도 통지 묶음에서도 조용히 사라진다."""
    return "kind " + ("IN" if notice else "NOT IN") + f" ({_CLASS_PH})"


def _reader(conn, user):
    """읽음을 세는 사람 id. 개인 모드는 개인 사람 하나(`user` 는 무시), 팀 모드는 `user`(id 나 `.user_id` 를 가진
    주체) — 사람이 없으면 None."""
    if config.is_team():
        return getattr(user, "user_id", user)
    me = people.personal_user(conn)
    return me["id"] if me else None


_UNREAD = ("NOT EXISTS (SELECT 1 FROM notification_read r"
           " WHERE r.notification_id=notification.id AND r.user_id=?)")


# 같은 날 같은 종류·같은 제목의 행을 목록 한 줄로 접는 열쇠(이슈 #1321). dedup 칸이 아니라 제목인 이유: 반복의
# 대부분이 dedup 이 비었거나(프리플라이트 차단의 옛 행) 행마다 다르다(결정은 결정 id 가 키에 든다) — 사람 눈에
# 같은 줄로 보이는 것이 접을 단위다. 날짜는 원장의 `at`(로컬 시각) 앞 10자다.
_FOLD_KEY = "substr(at,1,10), kind, title"


def recent(conn, *, kind="", limit=200, notice=None, user=None, fold=False):
    """`kind` 는 종류 하나(글자)나 여럿(목록)이다 — 비면 종류를 안 가린다.
    notice=None 은 갈래를 안 가린다 — 종류를 이미 콕 집은 자리(종류 칩)용.
    False 면 요구만, True 면 통지만. 각 행에 `is_read`(그 사람이 읽었나, 0/1)가 붙는다.

    `fold=True`(이슈 #1321)면 같은 날 같은 종류·같은 제목의 행을 **가장 최근 행 하나**로 접는다 — 그 행에
    `fold_n`(접힌 수)이 붙고, `is_read` 는 접힌 행이 **모두** 읽혔을 때만 1 이다. 상한(`limit`)은 접은 뒤의 줄
    수다. 접지 않으면 `fold_n` 은 1 이다."""
    reader = _reader(conn, user)
    read = ("EXISTS (SELECT 1 FROM notification_read r"
            " WHERE r.notification_id=notification.id AND r.user_id=?)")
    where, args = [], [-1 if reader is None else reader]
    # 종류 하나(글자) 또는 여럿(목록·튜플) — 알림함의 갈래 칩은 종류 둘을 한 번에 거른다(이슈 #2308 판 3).
    kinds = [kind] if isinstance(kind, str) else list(kind or ())
    kinds = [k for k in kinds if k]
    if kinds:
        where.append(f"kind IN ({','.join('?' * len(kinds))})")
        args.extend(kinds)
    if notice is not None:
        where.append(_class_where(notice))
        args.extend(NOTICE_KINDS)
    cond = (" WHERE " + " AND ".join(where)) if where else ""
    if fold:
        # 묶음마다 최신 id·수·읽음을 먼저 세고 그 id 의 행을 붙인다. 집계 하나에 맨 칼럼을 섞는 SQLite 의 MAX()
        # 특례는 집계가 둘 이상이면 성립하지 않는다(대표 행이 아무 행이 된다).
        sql = (f"SELECT notification.*, g.fold_n, g.is_read FROM (SELECT MAX(id) AS top, COUNT(*) AS fold_n,"
               f" MIN({read}) AS is_read FROM notification{cond} GROUP BY {_FOLD_KEY}) g"
               " JOIN notification ON notification.id=g.top ORDER BY g.top DESC LIMIT ?")
    else:
        sql = f"SELECT notification.*, 1 AS fold_n, {read} AS is_read FROM notification{cond} ORDER BY id DESC LIMIT ?"
    args.append(int(limit))
    return [dict(r) for r in conn.execute(sql, args)]


def unread_count(conn, *, notice=False, user=None, fold=False):
    """**미확인 요구** 건수. notice=True 면 통지 쪽을 센다. 읽음은 `notification_read` 만 본다(사람마다).

    기본이 요구인 이유는 NOTICE_KINDS 머리말에 있다 — 배지는 사람이 할 일만
    센다. 통지도 세는 길을 남겨 둔 것은 알림함의 통지 묶음이 자기 건수를
    내야 하기 때문이다(안 세면 "옮겼다"가 "지웠다"로 보인다).

    `fold=True`(이슈 #1321)는 `recent(fold=True)` 가 세우는 줄 단위로 센다 — 미확인 행이 하나라도 있는 접힌
    줄의 수다. 목록이 접어 보이는 자리의 배지는 이것을 써야 「미확인 N건」과 목록의 줄 수가 어긋나지 않는다."""
    reader = _reader(conn, user)
    base = "FROM notification WHERE " + _UNREAD + " AND " + _class_where(notice)
    sql = (f"SELECT COUNT(*) n FROM (SELECT 1 {base} GROUP BY {_FOLD_KEY})" if fold
           else f"SELECT COUNT(*) n {base}")
    r = conn.execute(sql, (-1 if reader is None else reader, *NOTICE_KINDS)).fetchone()
    return r["n"] if r else 0


def mark_read(conn, nid, user=None, *, fold=False):
    """이 사람이 이 알림을 읽었다고 적는다. 처음 읽었으면 True. 목록은 모두의 것이라 읽음만 사람마다 갈린다.

    `fold=True`(이슈 #1321)면 그 행과 같은 날 같은 종류·같은 제목의 행을 모두 읽음으로 적는다 — 접힌 줄 하나를
    눌렀는데 나머지가 미확인으로 남으면 그 줄이 계속 굵게 서고 배지도 안 준다."""
    reader = _reader(conn, user)
    if reader is None:
        return False
    if fold:
        cur = conn.execute(
            "INSERT OR IGNORE INTO notification_read(notification_id, user_id, at)"
            " SELECT n.id, ?, ? FROM notification n JOIN notification t ON t.id=?"
            " AND substr(n.at,1,10)=substr(t.at,1,10) AND n.kind=t.kind AND n.title=t.title",
            (reader, _now(), nid))
    else:
        cur = conn.execute(
            "INSERT OR IGNORE INTO notification_read(notification_id, user_id, at)"
            " SELECT id, ?, ? FROM notification WHERE id=?",
            (reader, _now(), nid))
    conn.commit()
    return cur.rowcount > 0


def mark_all_read(conn, user=None):
    reader = _reader(conn, user)
    if reader is None:
        return 0
    cur = conn.execute(
        "INSERT OR IGNORE INTO notification_read(notification_id, user_id, at)"
        " SELECT id, ?, ? FROM notification WHERE " + _UNREAD,
        (reader, _now(), reader))
    conn.commit()
    return cur.rowcount
