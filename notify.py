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
import notifshape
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
         # 저녁 알림 「세션이 정한 것」(이슈 #1963·#20794). **요구**다 — 정한 것을 사람이 보고 뒤집을 기회다. 통지면 기본 설정
         # (`phone_notice=hold`)에서 낮 묶음이 되어 「보고됨」이 안 찍히고 띄움 막기가 안 풀린다(설계 6.3).
         "dispose",
         # 권한 요청 폰 답(이슈 #1992). **요구**다 — 사람이 승인·거절해야 세션이 이어 간다.
         "perm_ask",
         # 권한 요청을 자동으로 승인했다(이슈 #20151). 할 일은 없지만 NOTICE_KINDS 에 넣지 않는다 — 통지면 기본 설정에서 낮
         # 묶음의 건수로만 남아 무엇을 승인했는지 사람이 못 본다.
         "perm_auto",
         # 팀 사본 동기화(이슈 #2294 판 C) — 남이 나를 담당으로 정했다·내 보낼 칸 줄이 막혔다·내 답이 졌다.
         # **요구**다 — 넘어온 이슈를 맡거나 막힌 줄·진 답을 사람이 봐야 끝난다.
         "team",
         # 팀 서버 연결(이슈 #2294 판 D) — 판 거절(426)·토큰 거절(401)에 들어선 순간 한 건. **요구**다 — 사람이 콘솔을
         # 갱신하거나 토큰을 바꿔야 끝난다. NOTICE_KINDS 에 넣지 않는다.
         "team_link",
         # 다시 챙길 날 아침 08:30(이슈 #20147). **요구**다 — 그 이슈를 닫거나 날짜를 다시 잡아야 끝난다. NOTICE_KINDS 에 넣지 않는다.
         "recheck",
         # 일 끝남(이슈 #20134 판 B) — 사람이 청한 일의 마지막 막는 것이 닫혔다. **요구**다 — 통지면 기본 설정
         # (`phone_notice=hold`)에서 폰에 안 가고 알림 배지에도 안 남는데, 승인 20134.7 답 3 은 「폰을 울리고 배지에도 선다」다.
         "work_done",
         # 계정 자동 전환·한도로 선 세션 깨우기(이슈 #20275). 둘 다 **통지**다 — 알림 자체로 일이 끝나서 NOTICE_KINDS 에 넣는다.
         "acct_switch", "limit_wake",
         # 계정 자동 전환 실패·하루 상한(이슈 #20275 최종 리뷰 I4). **요구**다 — 자동 전환이 멈췄으니 사람이 계정을 봐야
         # 세션이 안 선다. 통지(`acct_switch`)면 기본 설정(`phone_notice=hold`)에서 폰에도 배지에도 안 간다. NOTICE_KINDS 에 넣지 않는다.
         "acct_switch_fail",
         # 한도 알림 카드의 소리 차례(이슈 #20290, 설계서 4.1) — 모든 계정 한도·관제소가 안 깨움·로그인 끊김 재로그인·「내 손이
         # 필요」. **요구**다 — 사람이 계정을 바꾸거나 대화에서 보내야 끝난다. 조용한 고쳐 쓰기는 통지 `limit_wake` 로 낸다(둘 다 표지
         # `wd.acct`). NOTICE_KINDS 에 넣지 않는다.
         "acct_limit",
         # 예약 발송 실패(이슈 #20289, 시안 판단 15). **요구**다 — 사람이 그 글을 다시 보내거나 고쳐야 끝난다. 보냄은 알리지 않는다
         # (흐름 표지로만 보인다). NOTICE_KINDS 에 넣지 않는다.
         "sched_fail",
         # 음성 메시지 받아쓰기·보내기 실패(이슈 #20346). 예약 발송 실패와 같은 까닭으로 **요구**다.
         "voice_fail",
         # 세션이 사람 말과 다르게 처리했다(이슈 #20836, `said`). **요구**다 — 보고 틀리면 뒤집는다. 답할 것은 아니라 `TODO_KINDS` 에는 없다.
         "said_off",
         # 새 버전을 저절로 깐 결과(이슈 #20877, `autoupdate`). `update_done` 도 NOTICE_KINDS 에 넣지 않는다 — 낮 묶음에 건수로만 들면 버전이 안 보인다.
         "update_done", "update_fail",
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
# 가 있으면 그것이 이긴다, 이슈 #1236 `deliver_of`), gate_of 는 한
# 줄도 안 바뀐다(tests/test_notify.py::test_gate_of_is_blind_to_the_notice_class
# 가 그 경계의 파수꾼이다). 통지 행도 원장엔 그대로 쌓인다 — 지우면 낮 묶음이
# 셀 것도, 이 결정을 되돌릴 증거도 없어진다.
#
# 분류는 **화이트리스트**다 — 목록 밖은 전부 요구다. 아무도 분류 안 한 새
# 종류가 배지와 폰에서 조용히 사라지는 쪽이 더 나쁜 고장이라, 모르면 사람을 부른다.
NOTICE_KINDS = ("merge", "session_end", "watch_ok", "chain_done",
                "push_resume", "merge_resume", "decision_resume", "acct_switch", "limit_wake")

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

# 종류별 받는 방식(이슈 #1236, 개인 모드만) — 설정 `notify.deliver` 의 값 다섯 가지. 빈 값(설정 없음)은 「중요도대로」다.
# 폰 알림은 중요도로 울림을 가른다(4~5 배너, 3 소리, 2 무음) — 그래서 배너·소리는 보내는 note 의 중요도만 바꾼다.
# `quiet`(조용히)는 낱장을 울림 없이 알림판에만 싣는다(이슈 #20415 판 2). 알림함만(`inbox`)은 덮어쓰기 값이 아니라 갈래 방식이다.
DELIVER_MODES = ("banner", "sound", "quiet", "digest", "off")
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


def deliver_of(kind, pref, lane=None):
    """이 종류가 폰에 어떻게 가나 — `banner`·`sound`·`quiet`·`digest`·`inbox`·`off`, 또는 빈 값(중요도대로 = 옛 동작).

    차례(이슈 #20415 판 2): ① 사람이 종류에 명시한 덮어쓰기(`pref["deliver"]`)가 이긴다 ② 음소거(`mute_kinds`)는 `off`
    ③ 계정 한도 종류(`ACCT_KINDS`)는 갈래 밖이라 옛 판정 그대로 — `acct_switch`·`limit_wake` 는 `phone_notice` 가 `send` 가
    아니면 `digest`, 나머지는 빈 값(중요도대로) ④ 그 밖은 갈래(`lane`, 안 주면 종류로 `lane_of`)의 받는 방식 — 사람이 저장한
    값 아니면 공장값 ⑤ 묶음 알림 자신(`DIGEST_SELF`)은 알림함만·낮 묶음이 되지 않는다(소리면 소리, 그 밖은 조용히 — 숨기면
    묶은 행이 어디에도 안 닿는다). 순수 함수다(개인 모드 `emit_detail`·낮 묶음·설정 화면이 같은 답을 본다)."""
    mode = (pref.get("deliver") or {}).get(kind, "")
    if mode in DELIVER_MODES:
        return mode
    if kind in pref.get("mute_kinds", ()):
        return "off"
    if kind in ACCT_KINDS:
        if kind in ("acct_switch", "limit_wake") and pref.get("phone_notice", DEFAULTS["phone_notice"]) != "send":
            return "digest"
        return ""
    m = _lane_mode(pref, lane if lane in LANES else lane_of(kind))
    if kind in DIGEST_SELF:
        return "sound" if m == "sound" else "quiet"
    return m


def _lane_mode(pref, lane):
    return (pref.get("lanes") or {}).get(lane) or LANE_DEFAULT[lane]


def digest_on(pref):
    """낮 묶음이 돌 재료가 있나 — 어느 갈래 방식이 `digest` 이거나, 종류 덮어쓰기에 `digest` 가 있거나, 계정 종류가
    `digest` 로 읽히면 참. 낮 묶음(`tick.check_notice_digest`)은 이것이 거짓이면 안 돈다."""
    if any(_lane_mode(pref, ln) == "digest" for ln in LANES):
        return True
    if any(m == "digest" for m in (pref.get("deliver") or {}).values()):
        return True
    return any(deliver_of(k, pref) == "digest" for k in ACCT_KINDS)


def digest_where(pref):
    """「이 행의 받는 방식이 낮 묶음」인 SQL 조건과 인자 `(식, 인자 목록)` — `deliver_of(kind, pref, lane=row_lane(row))
    == "digest"` 와 같은 행을 고른다. 갈래와 무관한 종류(덮어쓰기·음소거·계정 종류)는 종류마다 `deliver_of` 로 가려 `kind IN`
    으로, 나머지는 `kind NOT IN (그 종류들·묶음 알림 자신) AND (LANE_SQL) IN (방식이 낮 묶음인 갈래)` 로 OR 한다. 빈 목록은 거짓(`0`)이다."""
    fixed = set((pref.get("deliver") or {})) | set(pref.get("mute_kinds", ())) | set(ACCT_KINDS)
    ours = sorted(k for k in fixed if deliver_of(k, pref) == "digest")
    lanes = [ln for ln in LANES if _lane_mode(pref, ln) == "digest"]
    parts, args = [], []
    if ours:
        parts.append(f"notification.kind IN ({','.join('?' * len(ours))})")
        args += ours
    if lanes:
        skip = sorted(fixed | set(DIGEST_SELF))
        parts.append(f"(notification.kind NOT IN ({','.join('?' * len(skip))}) AND ({LANE_SQL}) IN ({','.join('?' * len(lanes))}))")
        args += skip + lanes
    return ("(" + " OR ".join(parts) + ")" if parts else "0"), args


# 세션 CLI(`bin/notify --kind`)·`POST /api/notify` 의 `kind` 칸 → 알림 종류. 빈 값은 옛 그대로 `other` 다.
CLI_KINDS = {"": "other", "done": "report_done", "ask": "report_ask"}
# 같은 칸의 경보 갈래(결정 20415.6) — 종류는 `other` 그대로 두고 갈래만 `alert`(이상)로 덮는다. 종류를 새로 만들면 받는 방식·
# 알림함 머리 표를 또 늘려야 해서다. `CLI_KINDS` 와 키가 겹치지 않는다.
CLI_LANES = {"alert": "alert"}

# ── 관심사 갈래(이슈 #20415 판 2, 설계서 §5.1) ──────────────────────────────────────────────────────────
# 알림을 사람의 관심사 넷으로 가른다 — 폰 받는 방식(`deliver_of`)·알림함 머리·맨 위 카드가 이 표를 읽는다. 코드 상수다: 풀면
# 분류 안 된 새 종류가 조용히 사라진다. **표에 없는 종류는 `alert`(이상)** — `lane_of`·`LANE_SQL` 둘 다(`nightly`·`docs_stale` 도).
REPLY_MIN = 15      # 사람이 그 이슈 세션에 글을 보낸 뒤 이 분 안에 온 `other` 알림은 「내 글에 온 답」이다(판단 6)
LANES = ("ask", "alert", "result", "log")     # 앞일수록 먼저(요약·정렬 차례)
LANE_HEAD = {"ask": "답 필요", "alert": "이상", "result": "결과", "log": "기록"}
INTEREST = {
    # 답 필요 — `blocked` 는 세션 막힘이 기본이고 머지 보류·경합은 호출부가 `lane="alert"` 로 덮는다
    "decision": "ask", "perm_ask": "ask", "report_ask": "ask", "blocked": "ask", "recheck": "ask",
    # 답할 것은 아니지만 결정과 같은 설정으로 울려야 한다(이슈 #20836). 제목은 갈래 머리 없이 제 꼴이다(`notifshape.OWN_SHAPE`)
    "said_off": "ask",
    # 이상 신호 — `team` 은 팀 받기 멈춤이 기본이고 넘어온 이슈·내 답이 짐은 호출부가 `lane="result"` 로 덮는다
    "merge_fail": "alert", "watch_fail": "alert", "ci": "alert", "sched_fail": "alert", "voice_fail": "alert", "team": "alert",
    "hz_advisory": "alert", "license": "alert", "ddl_drift": "alert", "coord": "alert",
    "update_fail": "alert",
    # 맡긴 일 결과 — `dispose` 는 설계서 §5.1 의 기록이 아니다(알림함만이면 `emit_detail` 이 못 나가 보류 이슈가 안 풀린다)
    "report_done": "result", "plan_ready": "result", "work_done": "result", "cal_soon": "result", "briefing": "result",
    "mail_draft": "result", "remind": "result", "dispose": "result", "update_done": "result",
    # 기록만 — `batch`·`other` 는 뜻이 둘이라 `lane_of` 가 가르고 표에는 기록으로 둔다
    "session_end": "log", "chain_done": "log", "merge": "log", "decision_resume": "log", "merge_resume": "log",
    "push_resume": "log", "perm_auto": "log", "launch_blocked": "log", "spawn": "log", "dep_unblocked": "log",
    "next_round": "log", "watch_ok": "log", "pan_check": "log", "steward": "log", "team_link": "log",
    "batch": "log", "other": "log",
    # 계정 한도 카드는 받는 방식에 갈래를 안 쓴다(`deliver_of` ③) — 알림함 표시용 갈래만 준다
    "acct_switch": "log", "limit_wake": "log", "acct_switch_fail": "alert", "acct_limit": "alert",
}
# 갈래별 받는 방식(설정 `notify.lane.<갈래>`) — 키는 글자 키 시험이 리터럴을 요구해 풀어 적는다
LANE_KEYS = {"ask": "notify.lane.ask", "alert": "notify.lane.alert", "result": "notify.lane.result", "log": "notify.lane.log"}
LANE_CHOICES = {"ask": ("sound", "quiet", "inbox"), "alert": ("sound", "quiet", "inbox"),
                "result": ("sound", "quiet", "digest", "inbox"), "log": ("quiet", "digest", "inbox")}
LANE_DEFAULT = {"ask": "sound", "alert": "sound", "result": "quiet", "log": "inbox"}


def lane_of(kind, *, prio=3, reply=False, url=""):
    """종류(와 뜻이 둘인 종류의 단서) → 갈래. 순수 함수. `batch` 는 중요도 4 이상(실패)이 이상, 그 밖이 기록. `other` 는 내 글에
    온 답(`reply`)이 답 필요, 주소를 직접 준 것이 결과, 그 밖이 기록. 표에 없는 종류는 `alert`."""
    if kind == "batch":
        return "alert" if prio >= 4 else "log"
    if kind == "other":
        return "ask" if reply else ("result" if url else "log")
    return INTEREST.get(kind, "alert")


def _lane_sql():
    """원장 `notification` 행 하나의 갈래를 내는 SQL 식 — `lane_of`·`row_lane` 과 같은 답이어야 한다(시험이 지킨다).
    차례: 호출부가 `refs` 에 박은 갈래 → `batch` → `other`(답 → 주소) → `INTEREST` → 이상. 열은 전부 `notification.` 로 한정한다.
    `json_valid` 가드는 깨진 `refs` 가 식 전체를 던지게 하지 않으려는 것이다(`work.py` 선례)."""
    n = "notification"
    refs = f"CASE WHEN json_valid({n}.refs) THEN json_extract({n}.refs,'$.lane') END"
    lanes = ",".join(f"'{ln}'" for ln in LANES)
    reply = (f"EXISTS (SELECT 1 FROM issue_session_chat c WHERE c.issue_id={n}.issue_id AND c.state='sent' "
             f"AND c.created<={n}.at AND c.updated<={n}.at "
             f"AND c.created>=strftime('%Y-%m-%dT%H:%M:%S', {n}.at, '-{REPLY_MIN} minutes'))")
    whens = [f"WHEN {refs} IN ({lanes}) THEN {refs}",
             f"WHEN {n}.kind='batch' THEN CASE WHEN {n}.prio>=4 THEN 'alert' ELSE 'log' END",
             f"WHEN {n}.kind='other' THEN CASE WHEN {reply} THEN 'ask' WHEN COALESCE({n}.url,'')<>'' THEN 'result' ELSE 'log' END"]
    for ln in LANES:
        kinds = [k for k, v in INTEREST.items() if v == ln and k not in ("batch", "other")]
        whens.append(f"WHEN {n}.kind IN ({','.join(repr(k) for k in kinds)}) THEN '{ln}'")
    return "CASE " + " ".join(whens) + " ELSE 'alert' END"


LANE_SQL = _lane_sql()


def _row_get(row, key, default=None):
    if key not in row.keys():       # sqlite3.Row 도 dict 도 `keys()` 가 있다
        return default
    v = row[key]
    return default if v is None else v


def row_lane(row, conn=None):
    """원장 행(dict·Row: `kind`·`prio`·`url`·`refs`·`issue_id`·`at`) → 갈래. `refs` 에 호출부가 박은 `lane` 이 유효하면 그것,
    아니면 `lane_of`(`other` 의 「내 글에 온 답」은 `conn` 이 있을 때만 읽는다). 없는 열은 기본값으로 읽는다."""
    kind = _row_get(row, "kind", "")
    refs = _row_get(row, "refs", "")
    if refs:
        try:
            v = json.loads(refs)
        except (TypeError, ValueError):
            v = None
        if isinstance(v, dict) and v.get("lane") in LANES:
            return v["lane"]
    reply = (kind == "other" and conn is not None
             and _reply_to_me(conn, _row_get(row, "issue_id", None), _row_get(row, "at", "")))
    return lane_of(kind, prio=int(_row_get(row, "prio", 3)), reply=bool(reply), url=_row_get(row, "url", "") or "")


# 폰 알림 갈래(이슈 #20072) — note 의 `cls` 다섯 가지. 받는 쪽(웹 푸시 플러그인)이 낱장·맨 위 카드를 가르는 근거다.
# 게이트·받는 방식·중요도 판정은 이 갈래를 안 본다 — note 에 키가 더 실릴 뿐이다(웹 푸시·디스코드는 모르는 키를 무시한다).
# 해소를 시스템이 아는 할 일 — 폰에서 낱장·소리, 맨 위 카드가 센다(이슈 #20072 판단 2)
TODO_KINDS = ("merge_fail", "blocked", "decision", "perm_ask", "report_ask", "watch_fail", "recheck")


def phone_class(kind, prio, *, explicit, reply):
    """폰 알림 갈래 — `todo`·`reply`·`loud`·`check`·`info`. 순수 함수다.

    `explicit` 은 사람이 그 종류에 **명시한** 받는 방식(`pref["deliver"]` 만 — `deliver_of` 의 옛 설정 기본값과 다르다).
    배너·소리를 골랐으면 크게(판단 24). 할 일 종류는 받는 방식이 무엇이든 할 일이다. 통지·`other`·묶음 알림·중요도 3
    이하의 배치는 소식이고, 그 밖(해소 판정 없는 요구 종류, 중요도 4 이상 배치)은 확인할 것이다."""
    if kind in TODO_KINDS:
        return "todo"
    if reply and kind == "other":
        return "reply"
    if explicit in ("banner", "sound"):
        return "loud"
    if (kind in NOTICE_KINDS or kind in ("other", "notice_digest", "quiet_digest", "perm_auto")
            or (kind == "batch" and prio <= 3)):
        return "info"
    return "check"


def _iso_dt(value):
    """원장·대화 시각 글 → 시간대 없는 datetime. 두 표 모두 로컬 `YYYY-MM-DDTHH:MM:SS`(notify·tracker 의 `_now`)지만
    호출부가 `now=` 로 준 값에 시간대가 붙어 와도 벽시계 값으로 맞춰 잰다."""
    return datetime.datetime.fromisoformat(str(value)).replace(tzinfo=None)


def is_reply(conn, issue_id, at):
    """`at` 에 온 이 이슈의 `other` 알림이 「내 글에 온 답」인가(판단 6) — 사람이 보낸 세션 대화 글(`issue_session_chat`, 전달된
    `sent` 만)의 가장 늦은 것이 `at` 의 `REPLY_MIN` 분 안이면 참. `at` 뒤에 보냈거나 `at` 뒤에야 전달된(`updated`) 글은 안 센다 —
    그래서 나간 행을 나중에 다시 재도(웹 푸시 맨 위 카드) 발송 때와 같은 답이다. 읽기 실패는 예외 그대로다."""
    if not issue_id:
        return False
    r = conn.execute("SELECT MAX(created) FROM issue_session_chat WHERE issue_id=? AND state='sent' AND created<=? AND updated<=?",
                     (int(issue_id), at, at)).fetchone()
    if not r or not r[0]:
        return False
    gap = _iso_dt(at) - _iso_dt(r[0])
    return datetime.timedelta(0) <= gap <= datetime.timedelta(minutes=REPLY_MIN)


def _reply_to_me(conn, issue_id, at):
    """발송 때의 `is_reply` — 읽기 실패는 거짓이다. 원장 실패가 발송을 막지 않는 원칙과 같다."""
    try:
        return is_reply(conn, issue_id, at)
    except Exception as e:  # noqa: BLE001 — 갈래 판정 실패가 알림을 끊으면 안 된다
        print(f"[notify] 내 글 답 판정 실패(소식으로 친다): {e}", file=sys.stderr)
        return False


# 한도 알림 카드(이슈 #20290) — 이 넷은 갈래와 상관없이 표지 `wd.acct` 하나를 고쳐 쓴다(한 판에 카드 하나, 시안 판단 29).
ACCT_KINDS = frozenset({"acct_switch", "acct_switch_fail", "limit_wake", "acct_limit"})
ACCT_TAG = "wd.acct"
# 그 카드의 소리 표지 — note `tags` 에 실린다. `acct_limit` 은 이 표지가 있을 때만 폰을 울리고(`plugins/webpush/wpsend.py` 가
# 주소에 `wds=1` 을 단다), 표지 없는 `acct_limit` 은 울린 판의 조용한 고쳐 쓰기다(낮 묶음이 아니라 폰 카드를 조용히 갈아 끼운다).
ACCT_SOUND_TAG = "wd.sound"
# 결정 알림 카드(이슈 #20415) — 이슈마다 표지 하나(`wd.dec.<이슈>`)라 같은 이슈의 새 결정이 옛 카드를 고쳐 쓴다.
DEC_TAG_PREFIX = "wd.dec."
# 이슈도 주소도 없는 알림이 누르면 열 자리 — 종류별 기본 화면(경로, 접두 없이). 여기 없는 종류는 알림함 그 행이다.
DEFAULT_PLACE = {"watch_fail": "/infra/check", "batch": "/batch"}


def _answer_mid(conn, issue_id):
    """「내 글에 온 답」이 가리킬 마지막 내 글의 번호(이슈 #20883) — 못 읽으면 "" 이고 주소는 앞의 것 그대로다."""
    try:
        import talkpair
        return talkpair.last_mid(conn, issue_id)
    except Exception as e:  # noqa: BLE001 — 주소 조각 하나 때문에 알림이 끊기면 안 된다
        print(f"[notify] 답한 글을 못 찾았다(이슈 주소로 보낸다): {e}", file=sys.stderr)
        return ""


def note_url(kind, url, nid, issue_id, *, answered=""):
    """웹 푸시 note 의 주소 → `(채운 주소, url_auto)`. 차례: 내 글에 온 답(`answered` 가 그 글 번호, 이슈 #20883)이면 대화에서 그 글의 답
    `#a-<번호>` → 부른 쪽이 준 `url` 그대로 → 이슈 화면(`url_auto` True) →
    종류별 기본 화면(`DEFAULT_PLACE`) → 알림함 그 행(`#n<행 id>`, 적재 실패로 행이 없으면 알림함 첫 화면).
    원장 행의 주소 칸은 호출부가 준 값 그대로 두고 note 만 채운다(이슈 #2406·#20415)."""
    base = config.OPS_SVC_BASE.rstrip("/")
    if answered:                   # `url` 이 있으면 일반 대화의 `/talk/<번호>` 다(`_chat_url`)
        return f"{url or f'{base}/issues/{issue_id}/talk'}#a-{answered}", False
    if url:
        return url, False
    if issue_id:
        return f"{base}/issues/{issue_id}", True
    if kind in DEFAULT_PLACE:
        return f"{base}{DEFAULT_PLACE[kind]}", False
    if nid is not None:
        return f"{base}/notifications#n{nid}", False
    return f"{base}/notifications", False


def _slot(cls, nid, issue_id, kind=""):
    """note 표지 — 계정 한도 종류(`ACCT_KINDS`)는 `wd.acct`, 이슈 있는 결정은 `wd.dec.<이슈>`, 할 일은 `n<id>`(= `seq`), 내 글에 온 답은 `wd.talk.<이슈>`, 나머지는
    `i<id>`. 행 번호가 없으면 None."""
    if nid is None:
        return None
    if kind in ACCT_KINDS:
        return ACCT_TAG
    if kind == "decision" and issue_id:
        return f"{DEC_TAG_PREFIX}{issue_id}"
    if cls == "todo":
        return f"n{nid}"
    if cls == "reply":
        return f"wd.talk.{issue_id}"
    return f"i{nid}"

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
    """세션 CLI 알림(`bin/notify`·`/api/notify`)의 (종류, 이슈) — 갈래 키는 `CLI_KINDS` 로 이미 거른 값이다."""
    return CLI_KINDS.get(kind_key, "other"), (issue if issue else issue_from_title(title))


def cli_lane(kind_key):
    """세션 CLI 갈래 키의 덮을 관심사 갈래 — `CLI_LANES` 에 없으면 None(종류로 `lane_of` 가 정한다)."""
    return CLI_LANES.get(kind_key)


def in_quiet(minutes, start, end):
    """start==end 는 '조용시간 없음'이다 — 24시간 창으로 읽으면 알림이 죽는다."""
    if start == end:
        return False
    if start < end:
        return start <= minutes < end
    return minutes >= start or minutes < end


def load_pref(conn, user=None):
    """알림 거르기 설정(조용한 시간·최소 중요도·음소거·통지 보류·낮 묶음 시각). `user` 는 사람 설정의 사람이다 —
    None 이면 개인 사람이고 `setting` 표를 읽는다(`people.pref_get`).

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
    phone_notice = _get("notify.phone_notice")
    lanes = {}
    for ln in LANES:
        v = _get(LANE_KEYS[ln], None)
        if v not in LANE_CHOICES[ln]:
            # 옮김 — 기록 갈래를 저장한 적 없고 옛 `phone_notice=send`(통지도 폰으로)였던 사람은 기록이 조용히다(알림함만이 아니다)
            v = "quiet" if ln == "log" and v is None and phone_notice == "send" else LANE_DEFAULT[ln]
        lanes[ln] = v
    return {
        "quiet_from": _get("notify.quiet_from") or DEFAULTS["quiet_from"],
        "quiet_to": _get("notify.quiet_to") or DEFAULTS["quiet_to"],
        "min_prio": min_prio,
        "mute_kinds": tuple(k.strip() for k in raw.split(",") if k.strip()),
        "phone_notice": "send" if phone_notice == "send" else "hold",
        "digest_at": DEFAULTS["digest_at"] if digest_raw is None else parse_digest_at(digest_raw),
        "deliver": parse_deliver(_get("notify.deliver")),
        "lanes": lanes,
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


def _store(conn, at, kind, title, body, url, prio, issue_id, dedup, gate, refs=""):
    """원장 한 행. `user_id` 칸은 적지 않는다(NULL). `refs` 는 해소 판정 근거의 JSON 글(`_refs_text`, 이슈 #2355)."""
    cur = conn.execute(
        "INSERT INTO notification(at,kind,title,body,url,prio,issue_id,dedup,"
        "gate,refs) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (at, kind, title, body, url, prio, issue_id, dedup, gate, refs))
    conn.commit()
    return cur.lastrowid


def _failed_row(conn, dedup):
    """같은 `dedup` 으로 적었지만 발송이 실패한 마지막 행의 번호, 없으면 None."""
    if not dedup:
        return None
    r = conn.execute("SELECT id FROM notification WHERE dedup=? AND sent=0 AND gate='' AND cleared_at IS NULL"
                     " ORDER BY id DESC LIMIT 1", (dedup,)).fetchone()
    return r[0] if r else None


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
    # 모듈 밖 호출이 하나 있다 — `workspan._send_end` 가 emit 전에 같은 판정으로 막는다(원장 중복 행 막기). 뜻을 바꾸면 함께 본다.
    if not dedup:
        return False
    since = (datetime.datetime.fromisoformat(at)
             - datetime.timedelta(days=KEEP_DAYS)).isoformat(timespec="seconds")
    # **보낸 것만 '이미 알렸다'로 친다.** 발송이 실패한 행(gate='' 인데 sent=0)
    # 까지 세면 재시도가 영영 막힌다 — 발송처가 잠깐 죽은 사이의 알림이 통째로
    # 사라지는 길이다(2026-08-21 test_wake_quiet_decisions_publish_failure_retries
    # 가 잡았다, 이슈 #404 Task 10 전엔 옛 4h 재알림 그물의 동명 테스트였다).
    # 게이트에 막힌 행은 사람이 그렇게 정한 것이라 기본은 dedup 에 센다.
    # `sent_only=True` 는 그 기본을 뒤집는 opt-in 이다 — 정해진 시각에 도착
    # 하는 것 자체가 값인 호출부(브리핑)는 게이트만 된 이전 시도를 '이미
    # 도착'으로 치면 안 된다(G1 I-2, briefing._cmd_publish 만 켠다).
    if sent_only:
        cond = "sent=1"
    else:
        cond = "(sent=1 OR gate<>'')"
    # 거둔 행(`cleared_at`, 이슈 #2354)은 세지 않는다 — 해소돼 폰에서 치운 알림이다. 세면 30일 dedup(`blocked:<bg>`)이
    # 같은 세션의 다음 막힘을 폰에 못 가게 막는다.
    return conn.execute(
        "SELECT 1 FROM notification WHERE dedup=? AND at>=? AND cleared_at IS NULL"
        " AND " + cond + " LIMIT 1",
        (dedup, since)).fetchone() is not None


WATCH_END_KINDS = ("work_done", "report_done", "chain_done")


RINGING = ("sound", "banner")       # 소리를 내는 받는 방식


def watch_end_rang(conn, ids, since):
    """이슈 `ids` 가운데 하나의 끝남 알림이 `since` 뒤에 소리를 내며 갔나 — `_watch_rang` 의 거꾸로 된 차례(이슈 #20791). 조용히 간 것은 세지
    않는다. 세면 끝남 알림이 조용한 공장값에서 지켜보기의 끝이 한 번도 안 울린다. 완료 리포트(`report_done`)도 세지 않는다 — 머지가 남은 채 와서
    끝이 아닐 수 있고, 세면 뒤따르는 진짜 끝이 조용해진다."""
    ids = tuple(ids)
    return conn.execute("SELECT 1 FROM notification WHERE sent=1 AND rang=1 AND at>? AND kind IN ('work_done','chain_done')"
                        f" AND issue_id IN ({','.join('?' * len(ids))}) LIMIT 1", (since, *ids)).fetchone() is not None


def _watch_rang(conn, kind, issue_id, at):
    """지켜보던 그 이슈의 끝이 방금 울렸나(이슈 #20791) — 같은 소식이라 소리만 뺀다. 못 읽으면 거짓."""
    if kind not in WATCH_END_KINDS or issue_id is None:
        return False
    try:
        import livewatch
        return livewatch.rang(conn, issue_id, datetime.datetime.fromisoformat(at))
    except Exception as e:  # noqa: BLE001 — 소리 판정이 알림을 막지 않는다
        print(f"[notify] 지켜보기의 끝이 울렸는지 못 읽었다: {type(e).__name__}", file=sys.stderr)
        return False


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
    # 시킨 말과 다르게 한 것(`said_off`)도 삼키지 않는다 — 누르면 뒤집는 화면이라 곧이어 온 결정은 거기서 안 보인다.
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
        f" AND kind NOT IN ({_CLASS_PH}) AND (kind<>'report_done' OR ?='report_done') AND kind<>'said_off' LIMIT 1",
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


# 호출부가 스스로 판단해 접는 사유 — `seen` 은 그 이슈 대화 면을 보는 중이라 결정 카드가 화면에 이미 열린 새 결정이다
# (이슈 #20173, `batch.push_new_decision`). 사람이 고른 게이트처럼 거두기·폰 상태 카드(`retract.SYSTEM_GATES`)에 넣지 않는다 —
# 떠나면 미룬 알림이 따로 나간다.
# brief — 과부하가 오래가지 않아 안 울린 것(설정 `pc.overload_ring`, 이슈 #20886).
# tool — 바깥 도구 알림을 알림함에만(설정 `tool.notify`, 이슈 #20434). many — 「시킨 말과 다르게」가 그 이슈에서 하루 상한을 넘었다(`said.RING_MAX`, 이슈 #20836)
SUPPRESS_REASONS = ("superseded", "seen", "tool", "many", "brief")

# 보내지 않았어도 「알렸다」(True)로 치는 사유 — 같은 이슈·같은 제목 알림이 이미 닿아 사람이 보러 온다.
# False 면 `pushed` 일 때만 알림 시각을 찍는 호출부(결정 깨우기)가 tick 마다 다시 보낸다.
QUIET_OK = ("burst", "backoff")


# ── 발송처 자리(⑩) ────────────────────────────────────────────────────────
def _app_send(note):
    """폰 앱 발송처(이슈 #20594) — `apppush` 가 이 모듈을 싣는 쪽이라 부를 때 싣는다."""
    import apppush
    return apppush.send_note(note)


def _app_clear(seq):
    import apppush
    return apppush.clear(seq)


def _app_flush():
    import apppush
    apppush.flush()


_app_clear.flush = _app_flush      # `retract._flush` 가 쓸기 끝에 부르는 자리

_SINKS = {"discord": sinks.discord_send, "app": _app_send}      # 이름 → send(note) -> bool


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
    """플러그인이 발송처를 하나 더 등록한다(`webpush`). 같은 이름을 다른 함수로 다시 넣으면 거절."""
    register_sinks([(name, send)])


def sink(name):
    """등록된 발송처 함수. 없으면 None — 호출자가 「없으면 건너뛴다」를 스스로 쓴다."""
    return _SINKS.get(name)


# 거두기 함수 자리(이슈 #2354) — 발송처 이름 → clear(seq) -> bool. 해소된 알림을 폰 알림판에서 치운다
# (`retract.sweep`). 발송처와 같은 플러그인이 같은 이름으로 넣는다(`plugin_registry.Reg.sink_clear`).
_CLEARERS = {"app": _app_clear}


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


APP_PUSH_KEY = "app.push"     # 알림을 보낼 폰이 있나(`applink` 가 폰이 바뀔 때마다 맞춘다)


def enabled_sinks(env=None, conn=None):
    """켠 발송처 이름. env `WATCHDOG_NOTIFY_SINKS` 를 준 프로세스는 그 값 그대로다. 아니면 사이트 설정에, 알림을 받을 폰이 있으면 끝에
    `app` 을 더한다(이슈 #20594) — 폰을 이은 것이 곧 켠 것이라 설정을 따로 고치지 않는다. DB 를 못 읽으면 안 더한다.
    `conn` 을 주면 그 연결로 읽는다 — 화면마다 부르는 자리(`sink_state`)가 이미 쥔 연결이 있는데 DB 를 또 열지 않게."""
    env = os.environ if env is None else env
    names = [n.strip() for n in env.get("WATCHDOG_NOTIFY_SINKS", config.NOTIFY_SINKS).split(",") if n.strip()]
    if "WATCHDOG_NOTIFY_SINKS" in env or "app" in names:
        return names
    if conn is None:
        on = _ro_settings(APP_PUSH_KEY).get(APP_PUSH_KEY) == "1"
    else:
        try:
            on = tracker.setting_get(conn, APP_PUSH_KEY) == "1"
        except Exception:  # noqa: BLE001 — 못 읽으면 안 더한다(읽기 전용 길과 같다)
            on = False
    if on:
        names.append("app")
    return names


_SINKS_LOADED = False     # 콘솔 밖 프로세스가 플러그인 발송처를 지연 등록했나(프로세스당 한 번)


def _load_plugin_sinks():
    """켠 발송처가 표에 없을 때 한 번만 플러그인 발송처를 싣는다. 실패는 삼킨다 — 발송은 안 막힌다.

    콘솔은 시작할 때 `plugin_registry.load_all` 이 등록하므로 여기는 안 탄다. batch·merge-worker·
    remind·calsync·watch 같은 별도 프로세스가 이 길로 플러그인 발송처를 얻는다(순환 import 를 피해 함수 안에서)."""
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
    머지 워커: 자기 배포 뒤 `'Reg' object has no attribute 'sink_clear'` → 「등록 안 된 발송처: <이름>」). 배포를 거칠 수
    있는 프로세스(머지 워커)는 진입점에서 이걸 불러, 실린 모듈과 같은 판의 플러그인을 쥔 채 일한다. 폰 앱 발송처(`apppush`)도
    부를 때 싣는 모듈이라 폰이 있든 없든 같이 싣는다(폰은 워커가 사는 동안 이어질 수 있다)."""
    names = enabled_sinks()
    import apppush  # noqa: F401 — 폰이 없어도 싣는다: 오래 사는 워커는 배포 뒤에 이어진 폰을 새 판 파일로 읽지 않게
    import menucount  # noqa: F401 — `apppush` 가 결정 수를 셀 때 늦게 싣는 모듈이라 같은 까닭으로 함께 싣는다
    if any(n not in _SINKS for n in names):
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


# 사외 길 스위치·주인 키 — 정본은 여기고 `relay_client.K_ENABLED`·`K_OWNER` 가 이 값을 잇는다(알림 한 건이 무거운 `relay_client`
# 를 싣기 전에 두 키를 한 번에 읽게 — 이슈 #20014)
RELAY_ENABLED_KEY = "relay.enabled"
RELAY_OWNER_KEY = "relay.owner_login"
# 알림·링크 물러서기(이슈 #20219 판 3) — 지금 쓰는 자리(`relayreach` 가 쓴다)와 팀 서버 사내 주소(`relay_client` 가 쓴다)
RELAY_REACH_KEY = "relay.reach"
RELAY_LAN_KEY = "team.lan_url"


def _ro_settings(*keys):
    """콘솔 DB 의 `setting` 행을 읽기 전용으로 읽는다 — `{키: 값}`. DB 가 없거나 못 열면 빈 dict(바꾸지 않는 쪽)."""
    import sqlite3
    try:
        c = tracker.connect_ro(busy=2)
        try:
            marks = ",".join("?" * len(keys))
            return {k: str(v) for k, v in c.execute(f"SELECT key, value FROM setting WHERE key IN ({marks})", keys)}
        finally:
            c.close()
    except sqlite3.Error:
        return {}


def outside_note(note, *, base, outside):
    """`note` 의 `url` 과 `view` 단추 `url` 가운데 `base` 아래인 것만 `outside + 나머지` 로 바꾼 **사본**(순수).

    `base` 아래라 함은 `base` 와 같거나, 바로 다음 글자가 `/`·`?`·`#` 인 것이다(`https://tower:8097` 이 `https://tower:80970` 을
    먹지 않게). `http` 단추(토큰 헤더를 실은 복구 호출)와 남의 주소는 그대로 둔다. 이 머신 포트(관제소 호스트의 다른 포트,
    `config.port_origin`)는 `<outside>/offsite/<스킴>/<호스트:포트>/…` 로 바꾼다(이슈 #20059 판 3, 설계 4.3)."""
    base, outside = base.rstrip("/"), outside.rstrip("/")

    def fix(url):
        if isinstance(url, str) and url.startswith(base) and (len(url) == len(base) or url[len(base)] in "/?#"):
            return outside + url[len(base):]
        return config.port_offsite_url(url, outside)

    out = dict(note)
    if "url" in out:
        out["url"] = fix(out["url"])
    if isinstance(out.get("actions"), list):
        out["actions"] = [dict(a, url=fix(a.get("url"))) if isinstance(a, dict) and a.get("action") == "view" and "url" in a
                          else a for a in out["actions"]]
    return out


def _reach_rung(raw):
    """칸 `relay.reach` 글의 `rung`(`domain`·`lan`·`direct`) — 칸이 없거나 JSON 이 아니거나 셋 밖이면 `domain`(지금 그대로)."""
    import json
    try:
        rung = json.loads(raw).get("rung") if raw else None
    except (ValueError, AttributeError):
        return "domain"
    return rung if rung in ("lan", "direct") else "domain"


def _outside_pair(reach=True):
    """알림 주소를 바꿔야 하면 `(콘솔 주소, 바꿀 주소)`, 아니면 `None`.

    「도메인으로 열기」(`relay.enabled`)가 켜졌고 바꿀 주소가 설 때만 — 어느 프로세스든 DB·사이트 설정만 읽는다.
    `reach` 가 참이면 칸 `relay.reach`(`relayreach` 가 30초마다 재어 바뀔 때만 쓴다)의 단을 따른다 — 차례는 셋이다.
    `domain`(칸이 없거나 꼴이 틀려도 이것) → `https://<팀 서버>/c/<아이디>`, `lan` → `<team.lan_url>/c/<아이디>`(사내 주소가
    안 서면 도메인으로 내려간다), `direct` → `None`(콘솔 주소 그대로). **`reach=False` 는 단을 보지 않고 늘 도메인 주소다** —
    `domain_base` 가 쓴다(설치기가 처리기에 도메인을 `--domain` 으로 박으니 사내 주소가 거기 들어가면 안 된다).
    `relay_client`·`relayreach` 는 무거워(`notify` 를 import 하는 쪽이라 맨 위 import 는 순환이다) 옵트인했을 때만 싣는다.
    설정은 알림 한 건에 한 번만 연다 — 네 키를 한 번에 읽고 주인 아이디를 `outside_base` 에 넘긴다(이슈 #20014)."""
    rows = _ro_settings(RELAY_ENABLED_KEY, RELAY_OWNER_KEY, RELAY_REACH_KEY, RELAY_LAN_KEY)
    try:
        import relay_client
        if not relay_client.is_on(rows.get(RELAY_ENABLED_KEY)):
            return None
        owner = rows.get(RELAY_OWNER_KEY, "")
        rung = _reach_rung(rows.get(RELAY_REACH_KEY)) if reach else "domain"
        if rung == "direct":
            return None
        if rung == "lan":
            import relayreach
            lan = relayreach.lan_base(rows.get(RELAY_LAN_KEY, ""), owner)
            if lan:
                return (config.OPS_SVC_BASE, lan)
        outside = relay_client.outside_base(owner=owner)
    except Exception as e:  # noqa: BLE001 — 주소 바꾸기가 알림을 막으면 안 된다
        print(f"[notify] 알림 주소(도메인·사내)를 못 지었다 — 직접 주소로 보낸다: {type(e).__name__}: {e}", file=sys.stderr)
        return None
    return (config.OPS_SVC_BASE, outside) if outside else None


def domain_base():
    """「도메인으로 열기」가 켜져 있고 도메인 주소가 서면 그 주소(`https://<팀 서버>/c/<아이디>`, 끝 `/` 없음), 아니면 빈 값.

    알림의 링크와 같은 잣대(`_outside_pair`)지만 **물러서지 않는다**(`reach=False`) — 사내·직접 단이어도 늘 도메인 주소다.
    `bin/install-console-app` 이 이것을 데스크톱 처리기에 `--domain` 으로 박기 때문이다. 설정은 읽기만 한다
    (이슈 #20149)."""
    pair = _outside_pair(reach=False)
    return pair[1] if pair else ""


def outside_links(note):
    """사외 링크 모드(`_outside_pair`)면 `outside_note` 사본, 아니면 `note` 그대로 — `_dispatch` 가 발송처에 넘기는 바꾸기와 같다.
    원장 행 없이 발송처가 스스로 짓는 note(웹 푸시 맨 위 카드)도 같은 주소를 갖게 한다(이슈 #20072)."""
    pair = _outside_pair()
    return outside_note(note, base=pair[0], outside=pair[1]) if pair else note


def _dispatch(note):
    """켠 발송처 모두에 보낸다. 하나라도 성공이면 True(sent=1). 테스트는 이 함수를 바꾼다.

    실패로 끝나면 첫 사유를 `note[ERR_KEY]` 에 적는다(위 `ERR_KEY` 주석) — 사외 주소로 바꿔 보내도 사유는 부른 쪽 note 에 적는다.
    「도메인으로 열기」가 켜져 있고 도메인 주소가 서면 발송처엔 주소를 바꾼 사본이 간다(`outside_note`)."""
    orig = note
    note = outside_links(note)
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
        orig[ERR_KEY] = first or NO_REASON
    return ok


def _first_ref(title):
    """제목 안 첫 이슈 `#N` → N, 없으면 None(꼴 손질의 이슈 번호 — `issue_from_title` 과 달리 머리가 아니어도 읽는다).
    리포트·머지 요청 번호(「리포트 #2000480」)는 건너뛴다 — 규칙은 `notifshape.issue_ref` 하나다."""
    m = notifshape.issue_ref(title)
    return int(m.group(1)) if m else None


def _issue_title(conn, issue_id):
    """이슈 제목(꼴 손질용) — 못 읽으면 빈 글."""
    if not issue_id:
        return ""
    try:
        row = conn.execute("SELECT title FROM issue WHERE id=?", (issue_id,)).fetchone()
        return (row[0] if row else "") or ""
    except Exception:  # noqa: BLE001
        return ""


def _issue_head(conn, issue_id):
    """이슈 `(제목, 종류)` — 이슈가 없거나 못 읽으면 None. 대화(`kind='chat'`, 이슈 #20544) 판정과 꼴 손질의 이슈 제목이 한 질의를 같이 쓴다."""
    if not issue_id:
        return None
    try:
        row = conn.execute("SELECT title, kind FROM issue WHERE id=?", (int(issue_id),)).fetchone()
    except Exception:  # noqa: BLE001 — 이름을 못 읽어도 알림은 나간다
        return None
    return (row[0] or "", row[1]) if row else None


def _chat_name(head):
    """`_issue_head` 가 일반 대화(`kind='chat'`)의 것이면 그 이름, 아니면 None."""
    return head[0] if head and head[1] == tracker.CHAT_KIND else None


def _chat_url(url, issue_id):
    """일반 대화에 걸린 알림의 주소 — 비었거나 그 이슈 화면(`/issues/<번호>`·`/issues/<번호>/talk`)이면 `/talk/<번호>` 로."""
    iid = int(issue_id)
    if not url:
        return f"{config.OPS_SVC_BASE.rstrip('/')}/talk/{iid}"
    return re.sub(rf"/issues/{iid}(?:/talk)?(?=[#?]|$)", f"/talk/{iid}", str(url), count=1)


def shape_note(note, *, conn=None, issue_title=None):
    """발송 직전 꼴 손질(이슈 #20415 판 3) — 제목 `<갈래 머리 말> · <무엇이·어디서>`, 본문 `<요지>\n→ <갈 곳>`(`notifshape.shape`).

    갈래를 모르는 note·계정 종류(`ACCT_KINDS`)·이미 손질된 note(`shaped`)는 그대로 돌려준다. 이슈 번호는 `note["issue_id"]`,
    없으면 제목 첫 `#N` 이다. 이슈 제목은 `issue_title` 로 받고, 없으면 `conn` 으로 `issue` 표에서 읽는다(못 읽으면 `#N` 만).
    **터지지 않는다** — 안에서 무엇이 던져도 note 를 그대로 돌려주고 stderr 한 줄만 남긴다(알림이 꼴 때문에 빠지면 안 된다)."""
    try:
        lane = note.get("lane")
        if lane not in LANES or note.get("kind") in ACCT_KINDS or note.get("shaped"):
            return note
        title = str(note.get("title") or "")
        iid = note.get("issue_id") or _first_ref(title)
        if issue_title is None:     # 이슈 제목 질의는 `_issue_title` 한 곳 — `emit_detail` 은 원장 연결로 읽어 넘긴다
            issue_title = _issue_title(conn, iid) if conn is not None else ""
        t, b = notifshape.shape(lane, note.get("kind", ""), title, note.get("body", ""), note.get("url", ""),
                                about=note.get("about") or "", gist=note.get("gist") or "",
                                issue_id=iid, issue_title=issue_title, heads=LANE_HEAD)
        return dict(note, title=t, body=b, shaped=True)
    except Exception as e:  # noqa: BLE001
        print(f"[notify] 꼴 손질 실패(그대로 보낸다): {type(e).__name__}", file=sys.stderr)
        return note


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
                now=None, conn=None, dedup_sent_only=False, burst=True,
                backoff=True, refs=None, lane=None, about="", gist="", slot="", same_row=False):
    """(발송했나, 게이트 사유) — 사유가 빈 문자열이면 게이트는 통과한 것이다.

    발송은 `_dispatch` 가 켠 발송처 모두에 note 를 넘겨 한다. 발송처 고유 payload 가 필요한 호출자는 `sink(이름)` 으로
    그 발송처 함수를 직접 부른다. note 의 키는 `kind`·`title`·`body`·`url`·`prio`·`tags` 와 폰 알림 갈래 `cls`(`phone_class`,
    이슈 #20072)이고, 있을 때만 `actions`(아래), `url_auto`(부른 쪽이 주소를 안 줘 `url` 을 이슈 화면으로 채웠다는 표시), 원장 행이
    있으면 `seq`·`slot`(`_send_row`)이 더 실린다. 발송처는 모르는 키를 무시한다.

    `actions` 는 알림 단추 목록(`view` 꼴 dict — 결정 보기·권한 요청 같은 열기 단추)이다. 주면(빈 목록 포함) note 의
    `"actions"` 키로 실린다 — 웹 푸시는 그 가운데 `view` 단추만 싣고(빈 목록이면 단추 없음), 다른 발송처는
    무시한다. 원장 행에는 들어가지 않는다. 빈 목록도 「단추 없음」이라는 뜻이라 `is not None` 으로 가른다.

    suppress 는 **호출부가 스스로 접는 사유**다(예: 완주 알림이 대신 갔다).
    보내지 않되 원장엔 그 사유로 남긴다 — "왜 안 왔나"의 답이 화면에 있어야 한다.

    `dedup_sent_only=True` 는 dedup 판정을 sent=1 행만으로 좁힌다 — 조용시간·
    음소거로 게이트만 된 이전 시도는 '이미 도착'으로 안 친다. 기본은 False 라
    다른 호출부는 바이트 하나 안 바뀐다(브리핑만 켠다, G1 I-2).

    **관심사 갈래**(이슈 #20415 판 2): 알림마다 갈래 하나(`ask`·`alert`·`result`·`log`)를 정한다 — 호출부가 `lane=` 으로
    덮으면 그것(모르는 값은 stderr 한 줄 남기고 무시, `suppress` 와 같은 꼴), 아니면 `lane_of`(종류, `batch` 의 중요도,
    `other` 의 「내 글에 온 답」·호출부가 준 주소). 덮은 갈래는 원장 `refs` 에 `{"lane": …}` 로 남는다 — 종류만으로는 덮기를
    되살릴 수 없어서다(`row_lane`·`LANE_SQL` 이 읽는다). note 에는 `lane`·`mode`(받는 방식, 계정 종류는 빈 값)가 늘 실린다.

    **종류별 받는 방식**(이슈 #1236·#20415)은 `deliver_of(kind, pref, lane=갈래)` 가 정한다 — `off` 는 사유 `mute`, 알림함만
    (`inbox`)은 사유 `lane`, `digest` 는 아래 `notice`, `quiet`·`sound` 는 그대로 보낸다(웹 푸시가 note `mode` 로 울림을
    가른다). 종류에 **명시한** 덮어쓰기(`notify.deliver`)의 `banner`·`sound` 만 보내는 note 의 중요도를 4·3 으로 바꾼다 —
    갈래에서 온 소리는 중요도를 안 바꾼다. 원장 행의 중요도는 호출부가 준 값 그대로고, 조용시간 관통·최소 중요도·몰림
    비교도 그 값으로 잰다 — 받는 방식은 「어떻게 울리나」지 「얼마나 급한가」가 아니다.

    `lane` 막힘은 `gate_of`(조용시간 등) **앞**이다 — 밤에 난 기록 행이 `quiet` 를 받으면 아침 밤사이 묶음
    (`tick.check_quiet_release`)이 그 행을 세어 폰으로 끌어온다. 사람이 「알림함만」으로 고른 행은 어느 묶음에도 안 든다.

    **폰 발송 거르기 둘**(이슈 #1231, 개인 모드만): 순서는 suppress·mute·lane·gate_of → dedup → `notice` → `burst` 다.
    - `notice`: 받는 방식이 낮 묶음(`digest`)인 종류는 보내지 않는다 — `(False, "notice")`. 낮 묶음(`notice_digest`)이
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

    **꼴 하나**(이슈 #20415 판 3): 폰·데스크톱에 가는 note 는 `shape_note` 가 발송 직전 한 번 손질한다 — 제목 `<갈래 머리 말> · <about>`,
    본문 `<gist>` 다음 줄 `→ <갈 곳 이름>`. `about`(무엇이·어디서, 40자)·`gist`(한 줄 요지, 60자)는 호출부가 주는 선택 칸이고,
    안 주면 제목·본문에서 뽑는다. **원장 행의 제목·본문은 호출부가 준 그대로**고 손질은 발송 note 에만 닿는다(`shaped` 표시).
    계정 종류(`ACCT_KINDS`)는 손질하지 않는다.

    **일반 대화**(`kind='chat'` 이슈, 이슈 #20544)에 걸린 알림은 이름이 대상이고 주소가 `/talk/<번호>` 다 — `about` 을 안 주면 대화 이름을,
    `/issues/<번호>[/talk]` 주소는 `/talk/<번호>` 로 바꾼다(뒤의 `#…`·`?…` 는 그대로). 번호는 사람이 안 쓰는 이름이라 제목에 안 선다.

    `slot` 은 폰 알림 표지를 갈래가 정하는 값 대신 이 값으로 정한다(`_send_row`) — 같은 표지의 알림은 폰에서 앞 것을 바꿔 쓴다. 한 대화의
    결과·물음·이상이 한 장이 되게 하는 호출부(`plainpush`)만 쓴다. 거두기가 보는 `seq`(`n<행 id>`)는 그대로다.

    `same_row=True` 는 같은 `dedup` 의 발송 실패 행이 있으면 새 행을 안 쌓고 그 행으로 다시 보낸다(이슈 #20768) — 발송이 실패해도 알림함에는
    행이 남으므로, 다시 보내 보는 호출부가 같은 알림을 알림함에 여러 줄로 만들지 않게 한다. `dedup` 이 비었으면 아무 뜻이 없다.

    `refs` 는 해소 판정 근거 dict(이슈 #2355) — 원장 `refs` 칸에 JSON 글로 적힌다(게이트에 막힌 행도). 해소된 알림
    거두기(`retract.resolved`)가 읽는다. 발송 note 에는 안 실린다.

    `conn=` 을 넘길 땐 **열린 트랜잭션이 없어야 한다.** 적재가 그 연결에
    commit 을 치므로, 부르는 쪽이 쓰다 만 트랜잭션이 함께 커밋된다."""
    at = now or _now()
    if kind not in KINDS:
        print(f"[notify] 모르는 종류 {kind!r} — other 로 강등", file=sys.stderr)
        kind = "other"
    if suppress and suppress not in SUPPRESS_REASONS:
        print(f"[notify] 모르는 억제 사유 {suppress!r} — 무시", file=sys.stderr)
        suppress = ""
    if lane and lane not in LANES:
        print(f"[notify] 모르는 갈래 {lane!r} — 무시", file=sys.stderr)
        lane = None
    lane = lane or None
    if lane:
        if refs is None or isinstance(refs, dict):
            refs = dict(refs or {}, lane=lane)
        else:  # `emit()` 은 안 터진다 — dict 가 아닌 근거엔 갈래를 못 얹으니 원장엔 종류의 갈래로 남는다
            print(f"[notify] 판정 근거가 dict 가 아니라 갈래를 못 적었다(알림은 나간다): {type(refs).__name__}", file=sys.stderr)
    refs = _refs_text(refs)
    gate, nid, mode = "", None, ""
    explicit, reply = "", False
    issue_title, bare, answered = "", not url, ""
    ln = lane      # 원장을 읽으면 아래에서 답 판정까지 얹어 정하고, 못 읽었을 때만 끝에서 대체 계산한다(두 번 계산 안 함)
    try:
        own = conn is None
        c = conn or tracker.connect()
        try:
            # 게이트 사유가 dedup 을 이긴다 — 음소거한 종류의 두 번째 발생이
            # 화면에 "중복"으로 뜨면 사람이 엉뚱한 설정을 고친다.
            pref = load_pref(c)
            head = _issue_head(c, issue_id)
            chat = _chat_name(head)
            if chat is not None:
                about, url = about or chat, _chat_url(url, issue_id)
            # 갈래가 「내 글에 온 답」을 쓰니 게이트 앞에서 읽는다. `url` 은 호출부가 준 값이다(`note_url` 로 채우기 전).
            explicit = (pref.get("deliver") or {}).get(kind, "")
            reply = kind == "other" and _reply_to_me(c, issue_id, at)
            ln = lane or lane_of(kind, prio=prio, reply=reply, url=url)
            mode = deliver_of(kind, pref, lane=ln)
            # 음소거는 `deliver_of` 가 이미 읽었다(`off`) — gate_of 에는 빈 목록을 넘겨 명시한 받는 방식이 옛
            # `mute_kinds` 를 이기게 한다. 알림함만(`inbox`)은 조용시간보다 먼저 막는다(머리말 — 밤사이 묶음이 끌어오지 않게).
            gate = suppress or ("mute" if mode == "off" else "lane" if mode == "inbox" else
                                gate_of(kind, prio, at[11:16], dict(pref, mute_kinds=())))
            if not gate and _seen(c, dedup, at, sent_only=dedup_sent_only):
                gate = "dedup"
            if not gate and mode == "digest":
                gate = "notice"
            if not gate and burst and _burst(c, kind, prio, issue_id, url, at):
                gate = "burst"
            if not gate and backoff and _backoff(c, kind, title, prio, at, issue_id):
                gate = "backoff"
            nid = _failed_row(c, dedup) if same_row else None
            if nid is None:
                nid = _store(c, at, kind, title, body, url, prio, issue_id, dedup,
                             gate, refs=refs)
            elif gate:              # 다시 보내려니 막혔다 — 그 행이 막힌 행이 된다(밤사이 묶음이 사유로 센다)
                _update_row(c, nid, "UPDATE notification SET gate=? WHERE id=?", (gate,), "게이트 사유 기록")
            if not gate and _watch_rang(c, kind, issue_id, at):
                mode = "quiet"
            if not gate and reply and bare:
                answered = _answer_mid(c, issue_id)
            if not gate:            # 꼴 손질이 쓸 이슈 제목 — 못 읽으면 빈 값(`#N` 만)
                issue_title = head[0] if head else _issue_title(c, issue_id or _first_ref(title))
        finally:
            if own:
                c.close()
    except Exception as e:  # noqa: BLE001 — 원장 실패가 알림을 끊으면 안 된다
        print(f"[notify] 원장 적재 실패(발송은 계속): {e}", file=sys.stderr)
    ln = ln or lane_of(kind, prio=prio, url=url)       # 원장을 못 읽어도 note 에 실을 갈래(답 판정 없이)
    if gate in QUIET_OK:
        return True, gate
    if gate:
        return False, gate
    # 주소 없이 낸 알림을 누르면 첫 화면이 열렸다(이슈 #2406) — 원장 행의 주소는 호출부가 준 값 그대로다
    url, url_auto = note_url(kind, url, nid, issue_id, answered=answered)
    note = {"kind": kind, "title": title, "body": body, "url": url,
            "prio": _deliver_prio(explicit if mode != "quiet" else "", prio), "tags": list(tags or []),
            "cls": phone_class(kind, prio, explicit=explicit, reply=reply), "lane": ln, "mode": mode}
    if url_auto:  # 웹 푸시만 읽는다 — 답 장은 대화 화면을 연다(이슈 #20072 판단 23). 주소만 보고는 부른 쪽이 준 것과 못 가른다
        note["url_auto"] = True
    if actions is not None:
        note["actions"] = list(actions)
    if slot:
        note["slot_as"] = str(slot)
    note = shape_note(dict(note, issue_id=issue_id, about=about, gist=gist), issue_title=issue_title)
    for k in ("issue_id", "about", "gist"):       # 손질에만 쓴 칸 — 발송처에 새지 않는다(note 키 계약 그대로)
        note.pop(k, None)
    return _send_row(conn, nid, note, issue_id=issue_id), ""


def _send_row(conn, nid, note, *, issue_id=None):
    """적재된 행 하나를 발송하고 결과를 그 행에 적는다 — 성공이면 sent=1, 실패면 첫 사유.

    행 번호가 있으면 note 에 표지 `seq`(`n<행 id>`)를 싣는다(이슈 #2354) — 웹 푸시 발송처가 푸시 `tag` 로 옮겨,
    해소된 뒤 거두기(`retract.sweep`)가 같은 값으로 그 알림을 가리킨다. 다른 발송처는 모르는 키를 무시한다.
    note 에 갈래 `cls` 가 있으면 표지 `slot` 도 싣는다(`_slot`, 이슈 #20072) — 행 번호가 없으면 안 싣는다."""
    if nid is not None:
        note["seq"] = f"n{nid}"
    slot = note.pop("slot_as", "")
    if slot:
        note["slot"] = slot
    elif note.get("cls"):
        slot = _slot(note["cls"], nid, issue_id, note.get("kind", ""))
        if slot:
            note["slot"] = slot
    ok = _dispatch(note)
    if ok:
        _mark_sent(conn, nid, note.get("mode") in RINGING)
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


def _mark_sent(conn, nid, rang=False):
    """`rang` 은 소리를 내는 방식으로 보냈나 — 같은 소식을 지켜보기의 끝이 또 울리지 않게 읽는다(`watch_end_rang`)."""
    _update_row(conn, nid, "UPDATE notification SET sent=1, send_error='', rang=? WHERE id=?", (int(rang),), "발송 표시")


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


def working_sinks(conn=None):
    """(동작할 발송처 이름, 동작 못 할 이유) — 켠 것 중 등록됐고, discord 면 웹훅 파일이 있는 것. `conn` 은 `enabled_sinks` 로 넘긴다.

    「동작한다」는 보낼 길이 있다는 뜻이지 보내 봤다는 뜻이 아니다 — 실제로 닿는지는
    `send_test` 가 잰다. 플러그인 발송처 지연 등록은 `_dispatch` 와 같은 길로 탄다."""
    names = enabled_sinks(conn=conn)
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


def sink_state(conn, now=None):
    """알림 발송 상태. 정상이면 None, 아니면 {"why", "count", "first"}. 못 재면 던진다 — 「못 쟀다」와 「정상」을 갈라야 하는 자리(상태
    표시줄, 이슈 #20109)가 부르고, 화면 머리 띠는 `sink_health` 다.

    조건은 둘이다(결정 1103.11). ① 동작할 발송처가 0(`why="no_sink"`) ② 최근 24시간에
    게이트를 지났는데 못 보낸 행(`sent=0 AND gate=''`)이 1건 이상(`why="send_failed"`,
    `first` 는 가장 최근 행의 사유) — 혼자 모드는 마지막 발송 성공 **뒤**의 행만 센다(이슈 #2378, 회복한 일시 실패). **게이트에 막힌 행(조용시간·dedup·superseded·음소거)도
    sent=0 이라** `gate=''` 를 빼면 사용자 화면에 늘 띠가 선다(#1108 Task 0 실측: 하루 73건).

    모든 화면 렌더마다 부르므로 질의는 `idx_noti_at` 를 탄다(24시간 창만 읽는다). 사유는 센 수가 0 이
    아닐 때만 한 번 더 묻는다 — 정상인 화면은 질의 하나다."""
    ok, why = working_sinks(conn)
    if not ok:
        return {"why": "no_sink", "count": 0, "first": "; ".join(why) or NO_SINK}
    at = now or _now()
    since = (datetime.datetime.fromisoformat(at)
             - datetime.timedelta(hours=24)).isoformat(timespec="seconds")
    cond, args = "FROM notification WHERE at>=? AND sent=0 AND gate=''", (since,)
    n = conn.execute(f"SELECT COUNT(*) {cond}", args).fetchone()[0]
    if not n:
        return None
    # 회복한 실패는 세지 않는다(이슈 #2378) — 그 뒤에 한 건이라도 나갔으면 발송 길은 산 것이다. 이 띠는 「지금
    # 알림이 안 나간다」를 알리는 자리라, 일시 실패 한 건(배포 중 판 엇갈림)이 하루 내내 화면 머리에 서면 안 된다.
    # 못 나간 그 행은 알림함·`/notifications` 원장에 남는다.
    # 실패가 있을 때만 묻는다 — 정상 화면은 질의 하나 그대로다.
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


def sink_health(conn, now=None):
    """화면 머리 경고 띠의 상태 — `sink_state` 와 같되 무엇이 터져도 화면으로 흘리지 않는다(띠 없이 stderr 한 줄)."""
    try:
        return sink_state(conn, now)
    except Exception as e:  # noqa: BLE001 — 띠 하나 때문에 화면이 죽으면 안 된다
        print(f"[notify] 발송 상태를 못 쟀다(띠 생략): {e}", file=sys.stderr)
        return None


def prune(conn, days=KEEP_DAYS, now=None):
    """보존 초과 삭제. 읽음 여부와 무관하다 — 미확인을 남기면 알림함이 못 쓰게
    된다(1차 전달은 폰 푸시고, 여기는 놓친 것을 되찾는 자리다). 지워진 알림의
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
    """읽음을 세는 사람 id — 개인 사람 하나(`user` 는 무시), 사람이 없으면 None."""
    del user
    me = people.personal_user(conn)
    return me["id"] if me else None


_UNREAD = ("NOT EXISTS (SELECT 1 FROM notification_read r"
           " WHERE r.notification_id=notification.id AND r.user_id=?)")


# 같은 날 같은 종류·같은 제목의 행을 목록 한 줄로 접는 열쇠(이슈 #1321). dedup 칸이 아니라 제목인 이유: 반복의
# 대부분이 dedup 이 비었거나(프리플라이트 차단의 옛 행) 행마다 다르다(결정은 결정 id 가 키에 든다) — 사람 눈에
# 같은 줄로 보이는 것이 접을 단위다. 날짜는 원장의 `at`(로컬 시각) 앞 10자다.
_FOLD_KEY = "substr(at,1,10), kind, title"


def recent(conn, *, kind="", lanes=(), limit=200, notice=None, user=None, fold=False):
    """`kind` 는 종류 하나(글자)나 여럿(목록)이다 — 비면 종류를 안 가린다. `lanes` 는 관심사 갈래(`LANES`) 여럿이고 비면 안
    가린다 — 종류와 AND 다(알림함 갈래 칩, 이슈 #20415 판 2). 각 행에 `lane`(`LANE_SQL` 이 낸 갈래)이 붙는다.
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
    if lanes:
        lcond, largs = _lane_where(lanes)
        where.append(lcond)
        args.extend(largs)
    cond = (" WHERE " + " AND ".join(where)) if where else ""
    if fold:
        # 묶음마다 최신 id·수·읽음을 먼저 세고 그 id 의 행을 붙인다. 집계 하나에 맨 칼럼을 섞는 SQLite 의 MAX()
        # 특례는 집계가 둘 이상이면 성립하지 않는다(대표 행이 아무 행이 된다). 갈래는 붙인 대표 행에서 낸다 — 갈래로
        # 거른 묶음의 대표 행도 거른 안에 있어 같은 답이다.
        sql = (f"SELECT notification.*, g.fold_n, g.is_read, {LANE_SQL} AS lane FROM (SELECT MAX(id) AS top,"
               f" COUNT(*) AS fold_n, MIN({read}) AS is_read FROM notification{cond} GROUP BY {_FOLD_KEY}) g"
               " JOIN notification ON notification.id=g.top ORDER BY g.top DESC LIMIT ?")
    else:
        sql = (f"SELECT notification.*, 1 AS fold_n, {read} AS is_read, {LANE_SQL} AS lane"
               f" FROM notification{cond} ORDER BY id DESC LIMIT ?")
    args.append(int(limit))
    return [dict(r) for r in conn.execute(sql, args)]


def _lane_where(lanes):
    """갈래 거르기 — `(조건 글, 인자)`. 모르는 갈래는 버리고, 다 버려지면 아무 행도 안 맞는 조건이다."""
    lanes = (lanes,) if isinstance(lanes, str) else tuple(lanes)
    got = [ln for ln in LANES if ln in lanes]
    if not got:
        return "0", []
    return f"({LANE_SQL}) IN ({','.join('?' * len(got))})", got


def unread_count(conn, *, notice=False, lanes=None, user=None, fold=False, kinds=()):
    """**미확인** 건수 — 기본은 요구 종류만(`lanes` 도 `notice` 도 없을 때), notice=True 면 통지 쪽을 센다. 읽음은 `notification_read` 만 본다(사람마다).
    `lanes`(관심사 갈래 여럿, 이슈 #20415 판 2)가 주어지면 `notice` 대신 그 갈래의 안 읽은 것을 센다 — 알림함 머리 카드는
    답 필요·이상, 「모두 읽음」 수는 네 갈래 합이다.

    기본이 요구인 이유는 NOTICE_KINDS 머리말에 있다 — 배지는 사람이 할 일만
    센다. 통지도 세는 길을 남겨 둔 것은 알림함의 통지 묶음이 자기 건수를
    내야 하기 때문이다(안 세면 "옮겼다"가 "지웠다"로 보인다).

    `fold=True`(이슈 #1321)는 `recent(fold=True)` 가 세우는 줄 단위로 센다 — 미확인 행이 하나라도 있는 접힌
    줄의 수다. 목록이 접어 보이는 자리의 배지는 이것을 써야 「미확인 N건」과 목록의 줄 수가 어긋나지 않는다.

    `kinds`(이슈 #20485 8-2)는 그 종류들만 센다 — 알림함 「이 갈래 읽음」이 갈래와 종류 고름의 AND 로 안 읽은 줄이 있는지 본다."""
    reader = _reader(conn, user)
    if lanes is not None:
        cls, cargs = _lane_where(lanes)
    else:
        cls, cargs = _class_where(notice), NOTICE_KINDS
    kinds = [k for k in kinds if k]
    if kinds:
        cls += f" AND kind IN ({','.join('?' * len(kinds))})"
        cargs = [*cargs, *kinds]
    base = "FROM notification WHERE " + _UNREAD + " AND " + cls
    sql = (f"SELECT COUNT(*) n FROM (SELECT 1 {base} GROUP BY {_FOLD_KEY})" if fold
           else f"SELECT COUNT(*) n {base}")
    r = conn.execute(sql, (-1 if reader is None else reader, *cargs)).fetchone()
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


def bulk_stamp():
    """한꺼번에 읽은 것의 표식(이슈 #20680) — `at` 에 적는 마이크로초까지의 시각. 한 줄 읽음(`_now`, 초까지)과 꼴이 달라 「되돌리기」
    (`undo_read`)가 그 한 번에 읽은 것만 되돌린다."""
    return datetime.datetime.now().isoformat(timespec="microseconds")


_STAMP_RE = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}")


def bulk_count(conn, stamp, user=None):
    """그 표식으로 한꺼번에 읽은 접은 줄 수(목록·단추의 수와 같은 단위). 표식 꼴이 아니거나 이미 되돌렸으면 0."""
    reader = _reader(conn, user)
    if reader is None or not _STAMP_RE.fullmatch(stamp or ""):
        return 0
    return conn.execute("SELECT COUNT(*) FROM (SELECT 1 FROM notification WHERE id IN (SELECT notification_id FROM notification_read"
                        f" WHERE user_id=? AND at=?) GROUP BY {_FOLD_KEY})", (reader, stamp)).fetchone()[0]


def undo_read(conn, stamp, user=None):
    """한꺼번에 읽은 것을 안 읽음으로 되돌린다 — 그 전에 읽은 줄은 그대로다. 되돌린 행 수를 돌려준다."""
    reader = _reader(conn, user)
    if reader is None or not _STAMP_RE.fullmatch(stamp or ""):
        return 0
    n = conn.execute("DELETE FROM notification_read WHERE user_id=? AND at=?", (reader, stamp)).rowcount
    conn.commit()
    return n


def mark_lane_read(conn, lane, kinds=(), user=None, groups=None, at=None):
    """한 갈래의 안 읽은 알림만 읽음으로 적는다(이슈 #20485 8-2) — `mark_all_read` 와 같은 읽음 처리이고 다른 갈래는 그대로다. `lane` 이
    빈 글이면 갈래를 안 가린다. `at` 은 적을 시각이다(없으면 지금 — 되돌릴 것이면 `bulk_stamp`). 행 단위 갈래
    (`LANE_SQL`)로 가르므로 호출부가 덮은 갈래(`refs` 의 `lane`)도 목록과 같은 답이다. `kinds` 는 알림함의 종류 고름이다(AND).
    `groups` 는 거르기 글에 맞은 접은 줄의 `(날짜, 종류, 제목)` 열쇠들 — 주면 그 줄들만 적는다. 적은 행 수를 돌려준다."""
    reader = _reader(conn, user)
    if reader is None:
        return 0
    where, args = [_UNREAD], [reader]
    if lane:
        cond, cargs = _lane_where((lane,))
        where.append(cond)
        args += cargs
    kinds = [k for k in kinds if k]
    if kinds:
        where.append(f"kind IN ({','.join('?' * len(kinds))})")
        args += kinds
    n = 0
    for i in range(0, len(groups), 500) if groups is not None else [None]:
        w, a = list(where), list(args)
        if groups is not None:
            part = groups[i:i + 500]
            if not part:
                break
            w.append(f"({_FOLD_KEY}) IN (VALUES {','.join(['(?,?,?)'] * len(part))})")
            a += [x for g in part for x in g]
        cur = conn.execute("INSERT OR IGNORE INTO notification_read(notification_id, user_id, at)"
                           " SELECT id, ?, ? FROM notification WHERE " + " AND ".join(w), (reader, at or _now(), *a))
        n += cur.rowcount
    conn.commit()
    return n


def mark_all_read(conn, user=None, at=None):
    reader = _reader(conn, user)
    if reader is None:
        return 0
    cur = conn.execute(
        "INSERT OR IGNORE INTO notification_read(notification_id, user_id, at)"
        " SELECT id, ?, ? FROM notification WHERE " + _UNREAD,
        (reader, at or _now(), reader))
    conn.commit()
    return cur.rowcount
