"""google 의 배치 잡 다섯(판 G, 이슈 #1022) — 주간 업무 보고 · 일일 브리핑 둘 · 회신 초안 체류 알림 ·
임시보관함 오래된 초안 정리(이슈 #2138).

`plugin.py` 가 `JOBS` 를 `reg.batch` 로 넣는다. 핵심 `batch.CATALOG` 에 있던 줄과 payload 를
글자 그대로 옮겼다(주석 포함). 다른 것은 브리핑 payload 가 부르는 스크립트 경로 하나다 — `briefing.py`
가 `plugins/google/` 로 옮겨 배포 사본 자리(`{wd_dir}`) 안의 `plugins/google/briefing.py` 다. 카탈로그 줄의
계약(시각·요일을 payload 에 적지 않는다, `seed` 는 처음 한 번만 심는다)과 `run` 이름의 계약은 `batch.py`
의 `CATALOG`·`RUNNERS` 머리말이 정본이다(`mail_drafts.check` 는 관측·알림 전용 러너의 예외 쪽이다).
"""
import config
import draft_prune
import mail_drafts


def _self_repo():
    """세션 잡 셋이 뜰 저장소(이슈 #20179) — 관제소 일이라 관제소 트리가 든 저장소다(`config.SELF_REPO[0]`). 못 찾으면 빈 글이고
    `batch.session_repo` 가 「저장소 없음」(중립 작업 폴더)으로 읽는다. 등록 표를 읽어야 알아서 부를 때 푼다."""
    return config.SELF_REPO[0]


# ── 일일 브리핑 둘(이슈 #559) ───────────────────────────────────────────
#
# 3단 파이프라인의 마지막 단(`briefing.py collect` → 세션이 `note.json` 작성 →
# `briefing.py publish`)을 여기서 띄운다. 두 payload 는 각자 자기 슬롯 이름
# (open/close)을 스스로 안다 — 잡이 슬롯마다 갈려 있어 payload 를 매개변수화할
# 필요가 없다(옛 두 push payload 를 하나로 합친 것과 반대 방향: 여기는 원래부터
# 잡이 둘이다). note 계약과 작성 규칙은 `briefing.py guide` 가 출력한다(이슈 #602).
_DAY_OPEN_PAYLOAD = """
평일 아침 «개시» 브리핑이다. 사실은 `collect` 가 코드로 재고, 이 세션은 그 사실을 읽고 판단을 `note.json` 에 쓴 뒤 발행한다.
1. `python3 {wd_dir}/plugins/google/briefing.py collect --slot open --json` 을 돌린다. **경로는 배포본이다** — 세션은 관제소 저장소 체크아웃(못 찾으면 중립 작업 폴더)에서 뜨지만 그 자리의 코드는 배포된 것과 다를 수 있다. 종료코드 **3** 이면 접는 날(주말·공휴일)이라 아무것도 쓰지 않고 끝낸다. **1** 이면 stderr 의 오류를 그대로 보고하고 끝낸다. **0** 이면 stdout 의 JSON 이 facts 다.
2. `python3 {wd_dir}/plugins/google/briefing.py guide --slot open` 을 돌려 나온 지침을 끝까지 읽는다. note 의 필드와 상한과 근거 규칙은 그 지침이 정본이다.
3. 지침이 알려 준 자리에 `note.json` 을 쓴다.
4. `python3 {wd_dir}/plugins/google/briefing.py publish --slot open` 을 돌린다. **`--no-notify` 를 붙이지 마라** — 사람에게 알리는 것이 이 잡의 목적이다.
커밋, 문서 수정, 다른 파일 편집 같은 부수 작업은 하지 않는다. 권한 컨펌은 통과된 것으로 본다(비대화형). 마지막에 한 줄로 보고하라 — collect 종료코드(접었으면 그 사실), note.json 작성 여부, publish 결과.""".lstrip("\n")

_DAY_CLOSE_PAYLOAD = """
평일 저녁 «마감» 브리핑이다. 사실은 `collect` 가 코드로 재고, 이 세션은 그 사실을 읽고 판단을 `note.json` 에 쓴 뒤 발행한다.
1. `python3 {wd_dir}/plugins/google/briefing.py collect --slot close --json` 을 돌린다. **경로는 배포본이다** — 세션은 관제소 저장소 체크아웃(못 찾으면 중립 작업 폴더)에서 뜨지만 그 자리의 코드는 배포된 것과 다를 수 있다. 종료코드 **3** 이면 접는 날(주말·공휴일)이라 아무것도 쓰지 않고 끝낸다. **1** 이면 stderr 의 오류를 그대로 보고하고 끝낸다. **0** 이면 stdout 의 JSON 이 facts 다.
2. `python3 {wd_dir}/plugins/google/briefing.py guide --slot close` 을 돌려 나온 지침을 끝까지 읽는다. note 의 필드와 상한과 규칙은 그 지침이 정본이다.
3. 지침이 알려 준 자리에 `note.json` 을 쓴다.
4. `python3 {wd_dir}/plugins/google/briefing.py publish --slot close` 을 돌린다. **`--no-notify` 를 붙이지 마라** — 사람에게 알리는 것이 이 잡의 목적이다.
커밋, 문서 수정, 다른 파일 편집 같은 부수 작업은 하지 않는다. 권한 컨펌은 통과된 것으로 본다(비대화형). 마지막에 한 줄로 보고하라 — collect 종료코드(접었으면 그 사실), note.json 작성 여부, publish 결과.""".lstrip("\n")


_ITEMS = {
    "weekly-report": {
        "name": "주간 업무 보고 작성",
        "action": "session",
        "seed": [("3", "08:30")],
        "repo": _self_repo,
        "payload": (
            "/weekly-report\n\n"
            "이번 주 업무 보고서를 작성하라. 위 슬래시 커맨드(= `weekly-report` "
            "스킬)가 절차의 SOT 다 — 안 걸렸으면 세션 시작 즉시 그 스킬을 직접 "
            "호출해서 따라라."),
    },
    # 일일 브리핑 둘(이슈 #559) — **평일만** 돈다. 아래 시각은 처음 한 번
    # 심는 값이고 그 뒤 정본은 배치 화면이다(사람이 바꾼다). 08:10 은 09:00
    # 배치 push 이전, 18:10 은 18:00 배치 push 직후로 골랐다. 두 격자 모두
    # 비어 있음을 확인했다(가장 가까운 이웃은 목요일 08:30 주간보고 · 평일
    # 18:00 배치 push). `action` 이 `command` 가 아니라 `session` 인 이유:
    # 「오늘 하면 좋은 일」은 판단이라 코드가 못 쓴다 — 순수 집계는 이미
    # `collect` 가 코드로 한다.
    "day-open": {
        "name": "일일 브리핑 — 업무 개시",
        "action": "session",
        "seed": [("0,1,2,3,4", "08:10")],
        "repo": _self_repo,
        "payload": _DAY_OPEN_PAYLOAD,
    },
    "day-close": {
        "name": "일일 브리핑 — 업무 마감",
        "action": "session",
        "seed": [("0,1,2,3,4", "18:10")],
        "repo": _self_repo,
        "payload": _DAY_CLOSE_PAYLOAD,
    },
    # 사람 기억에 걸려 있던 트리거의 알림화(이슈 #363). **둘 다 `command`
    # 이고 알림만 낸다** — 발송·교체는 그대로 사람 손이다(공리 2). 세션을
    # 안 띄우므로 조용한 날의 값은 IMAP·Confluence 왕복 한 번씩뿐이다. 셋째였던
    # 매뉴얼 낡음 초안 SLA 는 #742 에서 낡음 트랙과 함께 걷어냈다(그 입력이 143
    # 컷오버로 끊겼다). 둘째 `studio-license` 는 판 D(#998)에서 edgesquare
    # 플러그인(`plugins/edgesquare/esq_jobs.py`)으로 옮겼다 — 아래 시각 근거는 둘 몫이다.
    #
    # 시각은 전부 10분 격자의 빈 칸에서 골랐다(`_AT_RE` 주석 — 격자 밖은 다음
    # tick 으로 밀려 화면이 말하는 시각과 도는 시각이 갈린다). 08:20 은 일일
    # 브리핑(08:10)과 주간보고(08:30) 사이, 09:40 은 edge-push(09:00)와 CI
    # 검사(10:00) 사이다. 둘 다 조용시간(~07:30) 밖이라 아침 첫 알림이 게이트에
    # 걸려 사라지지 않는다.
    #
    # **초안 체류는 평일만**이다 — 고객 회신은 평일에 나가므로 토·일 알림은
    # 사람이 할 수 없는 일을 재촉하는 것이다.
    "mail-draft-stale": {
        "name": "회신 초안 체류 알림",
        "action": "command",
        "run": "mail_draft_stale",
        "seed": [("0,1,2,3,4", "08:20")],
    },
    # 임시보관함 오래된 초안 정리(이슈 #2138, 사용자 결정 11-27). 저장한 지 30일 넘은 초안을 휴지통으로
    # 옮기고 옮긴 건수만 알린다(0 이면 조용). **이 잡은 보는 잡이 아니라 옮기는 잡이다** — 무엇을 옮길지는
    # 코드(`gmail.py prune-drafts` 의 나이 기준)가 정하고, 휴지통은 30일 보관이라 되살릴 수 있다.
    # 월 07:50 은 체류 알림(월 08:20)의 재고 셈보다 먼저 돌려고 골랐다 — 치울 초안을 「재고」로 부른 뒤
    # 같은 아침에 치우지 않는다. 10분 격자의 빈 칸이고 조용시간(~07:30) 밖이다.
    "mail-draft-prune": {
        "name": "임시보관함 오래된 초안 정리",
        "action": "command",
        "run": "mail_draft_prune",
        "seed": [("0", "07:50")],
    },
}

# 키 → `reg.batch` 의 함수 인자. 이름은 위 항목에 있고 함수는 여기 있다 — 실행기가 있는 것은 하나다.
_FNS = {
    "weekly-report": {},
    "day-open": {},
    "day-close": {},
    "mail-draft-stale": {"run": mail_drafts.check},
    "mail-draft-prune": {"run": draft_prune.run},
}

JOBS = [(key, item, _FNS[key]) for key, item in _ITEMS.items()]
