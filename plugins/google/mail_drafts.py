#!/usr/bin/env python3
"""초안 체류 알림(관제소 이슈 #363 트리거 1) — 임시보관함에 묵은 회신 초안.

**왜 알림만 하나**: 메일 초안 작성은 자동인데 발송은 100% 사람 손이다(공리 2 —
외부 영향 행동은 컨펌). 그 경계를 이 모듈이 넓히지 않는다. 여기서 하는 일은
"며칠 묵었다"를 사람에게 말하는 것뿐이고, 발송은 지금처럼 사람이 한다.

**체류시간은 Date 헤더로 못 잰다.** 초안은 IMAP APPEND 로 들어가 Date 헤더가
비어 있다(2026-09-22 실측: 임시보관함 25통 전부 빈 값). 서버가 든 수신시각
(INTERNALDATE)만이 유일한 시계라, `gmail.py list --with-meta` 가 그 줄을 내도록
같은 판에서 열었다.

**표적은 회신 초안 하나다.** 임시보관함에는 주간보고·납품 안내처럼 *일부러*
초안으로 두는 보고용 산출물이 상시 산다(gmail CLAUDE.md 의 `--draft` 규약).
그걸 함께 울리면 매일 참인 알림이 되어 사람이 배지 전체를 버린다 —
`notify.NOTICE_KINDS` 머리말이 실측으로 경고한 바로 그 붕괴다. 그래서 제목이
`Re:` 로 시작하는 것(=받은 메일에 대한 회신)만 이름을 부르고, 나머지는 건수만
꼬리에 붙인다.

**같은 (발신·제목)은 한 건이고 시계는 제일 최근 벌이다.** 회신 초안은 고쳐
저장할 때마다 새 벌이 쌓인다(실측: 같은 제목 6벌). 제일 오래된 벌로 재면 방금
손댄 초안이 "6일 묵었다"로 울린다 — 사람이 아직 쓰는 중인 것을 재촉하는 셈이다.

**나이 띠 — 회신 초안도 오래되면 재고다.** 첫 판은 "24시간 넘은 회신"을 전부
이름 불렀는데, 독립 리뷰가 라이브로 재 보니 그게 7건이고 17~70일짜리였다
(제목이 `회신 초안 v1200`·`1차 회신 초안 v1610` 인 것들 — **일부러 둔 재고**다).
그대로 두면 사람이 그 7건을 치울 때까지 평일마다 같은 목록이 뜨고, 그건 이
모듈이 피하려던 상태 그 자체다. 그래서 이름을 부르는 것은 **문턱을 최근에
넘은 띠**(24시간~7일)뿐이고, 그보다 오랜 것은 건수로만 센다 — 부를 것이
하나도 없으면 아무것도 보내지 않는다.

**재고는 월요일에 한 번 부른다.** 나이 띠만 두면 8일째부터 영영 조용해져,
진짜로 잊힌 회신이 재고에 섞여 사라진다. 주 1회는 무시를 습관으로 만들지
않는 빈도이고, 그 하루가 「이번 주에 보낼 것」을 정하는 날이다.

**재고의 위 끝은 30일이다.** 저장한 지 30일 넘은 초안은 주간 정리 잡(`draft_prune`,
이슈 #2138)이 월요일 이 잡보다 먼저 휴지통으로 옮긴다. 그래서 재고는 7~30일짜리만
남고, 치울 초안을 「재고」로 부른 뒤 같은 아침에 치우는 일이 없다.
"""
import datetime
import os
import re
import subprocess

import assist
import google_gapi
import notify

GAPI_DIR = google_gapi.GAPI_DIR      # gmail.py 의 자리(판 F) — 맨 python3 으로 부른다

# 조회 상한. `gmail.py list` 는 최신순으로 자르므로 넘치면 **오래된 것부터**
# 잘린다 — 잘린 쪽이 정확히 이 잡의 표적이라 상한을 낮게 두면 안 된다. 첫 판의
# 100 은 이미 포화였다(2026-09-22 IMAP `SEARCH ALL` 실측 **186통** — 86통이
# 조용히 떨어졌다). 여유 두 배로 잡고, **상한에 닿은 회차는 요약 줄에 적는다**:
# 잘렸다는 사실을 아무도 못 보면 상한은 다시 조용히 낡는다.
LIMIT = 400

# IMAP 왕복. assist.TIMEOUT(20초)은 카드 하나가 화면을 붙잡는 시간이라 짧게
# 잡힌 값이고, 여기는 무인 배치라 늦어도 사람을 기다리게 하지 않는다.
TIMEOUT = 90

# 며칠 묵으면 부르나. 고객 회신은 당일 나가는 것이 기본이라 하루를 넘긴
# 시점에 부른다.
STALE_HOURS = 24

# 이보다 오래되면 「잊은 것」이 아니라 「둔 것」으로 본다(머리말 나이 띠).
SHELF_DAYS = 7

# 재고만 있는 날에도 부르는 요일(월요일 = `date.weekday()` 0).
SHELF_DOW = 0

# `Re:` · `RE:` · `Re[2]:` · `답장:` 까지. 접두가 없으면 회신 초안이 아니다.
_REPLY_RE = re.compile(r"^\s*(re\s*(\[\d+\])?\s*:|답장\s*:)", re.I)

DRAFTS_URL = "https://mail.google.com/mail/u/0/#drafts"


# ── 순수 계산(테스트 대상) ──────────────────────────────────────────────

def _parse_iso(value):
    try:
        dt = datetime.datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    # tz 없는 값이 섞이면 아래 뺄셈이 TypeError 로 터진다 — 읽는 쪽이 못 믿을
    # 입력(서버 응답)이라 모르면 UTC 로 본다.
    return dt if dt.tzinfo else dt.replace(tzinfo=datetime.timezone.utc)


def group(rows):
    """초안 행 → 제목별 [{subject, n, newest, reply}]. 최근 벌이 시계다.

    `internal` 이 빈 행(구 출력·파싱 실패)은 **버리지 않고 시각 없음으로 남긴다**
    — 버리면 시계를 못 읽은 초안이 '없는 것'이 되어 조용히 영영 안 울린다."""
    by = {}
    for r in rows:
        subject = (r.get("subject") or "").strip()
        # 묶음 키에 발신을 넣는다 — 제목만으로 묶으면 제목이 같은 다른 스레드가
        # 한 항목으로 합쳐지고 `n`(벌 수)이 실제와 달라진다(독립 리뷰 Minor).
        got = by.setdefault((r.get("frm") or "", subject),
                            {"subject": subject, "n": 0,
                             "newest": None,
                             "reply": bool(_REPLY_RE.match(subject))})
        got["n"] += 1
        at = _parse_iso(r.get("internal") or "")
        if at and (got["newest"] is None or at > got["newest"]):
            got["newest"] = at
    return sorted(by.values(),
                  key=lambda g: (g["newest"] is not None,
                                 g["newest"] or datetime.datetime.min.replace(
                                     tzinfo=datetime.timezone.utc)))


def pick(groups, now, hours=STALE_HOURS, shelf_days=SHELF_DAYS):
    """(부를 회신, 재고 회신 수, 그 밖 묵은 것 수, 시각 못 잰 묶음 수).

    넷으로 가르는 이유는 각각 다른 행동을 낳기 때문이다 — 첫째는 이름을 부르고,
    둘째·셋째는 건수로 세고, **넷째는 이 트랙의 유일한 fail-open 이라 요약 줄로
    올린다**. 시각을 못 읽은 묶음을 그냥 버리면 `gmail.py` 의 `Internal-Date`
    줄이 사라진 날 `check` 가 「묵은 것 없음」으로 조용히 통과한다(독립 리뷰가
    설치본으로 재현: 100통 전부 빈 값 → targets 0 · ok True)."""
    cutoff = now - datetime.timedelta(hours=hours)
    shelf_at = now - datetime.timedelta(days=shelf_days)
    unmeasured = sum(1 for g in groups if g["newest"] is None)
    stale = [g for g in groups if g["newest"] is not None and g["newest"] < cutoff]
    reply = [g for g in stale if g["reply"]]
    return ([g for g in reply if g["newest"] >= shelf_at],
            len([g for g in reply if g["newest"] < shelf_at]),
            len([g for g in stale if not g["reply"]]),
            unmeasured)


def _age(g, now):
    delta = now - g["newest"]
    days = delta.days
    return f"{days}일" if days >= 1 else f"{delta.seconds // 3600}시간"


def digest(targets, shelf, others, now, hours=STALE_HOURS,
           shelf_days=SHELF_DAYS, shelf_dow=SHELF_DOW):
    """(제목, 본문). 부를 것이 없으면 (None, None) — 무소음이 기본이다.

    재고만 있는 날은 **월요일에만** 부른다(머리말). 그 하루가 없으면 8일째부터
    영영 조용해져 진짜로 잊힌 회신이 재고에 섞여 사라진다."""
    if not targets:
        if shelf and now.astimezone().date().weekday() == shelf_dow:
            return (f"임시보관함에 회신 초안 재고 {shelf}건 — {shelf_days}일 넘음",
                    "이번 주에 보낼 것을 고르거나 지워라.\n"
                    + (f"그 밖에 묵은 초안 {others}건 — 보고용으로 본다\n"
                       if others else "")
                    + "발송은 사람이 한다 — 이 알림은 발송하지 않는다.")
        return None, None
    title = f"회신 초안 {len(targets)}건이 {hours}시간 넘게 임시보관함에 있다"
    lines = [f"· {g['subject']} — {_age(g, now)}"
             + (f" (초안 {g['n']}벌)" if g["n"] > 1 else "")
             for g in targets]
    if shelf:
        lines.append(f"(재고 {shelf}건 — {shelf_days}일 넘어 이름은 안 부른다)")
    if others:
        lines.append(f"(그 밖에 묵은 초안 {others}건 — 보고용으로 본다)")
    lines.append("발송은 사람이 한다 — 이 알림은 발송하지 않는다.")
    return title, "\n".join(lines)


# ── 실행 ────────────────────────────────────────────────────────────────

def fetch(limit=LIMIT):
    """임시보관함 목록. 파싱의 정본은 `assist.parse_mail` 하나다 — 블록 형식은
    불변 계약이라 독자가 둘로 갈리면 한쪽만 낡는다."""
    p = subprocess.run(
        ["python3", "gmail.py", "list", "--folder", "drafts",
         "--limit", str(limit), "--with-meta"],
        capture_output=True, text=True, timeout=TIMEOUT, cwd=GAPI_DIR)
    if p.returncode != 0:
        tail = ((p.stderr or "") + "\n" + (p.stdout or "")).strip().splitlines()
        raise RuntimeError(tail[-1] if tail else f"종료코드 {p.returncode}")
    return assist.parse_mail(p.stdout)


def check(now=None):
    """배치 러너 — `(ok, 한 줄)`.

    **부를 것을 찾은 회차도 `ok` 는 True 다.** 이 잡의 일은 *보는 것*이고 결과의
    전달자는 알림이다(`batch.RUNNERS` 머리말의 관측·알림 전용 예외 · `ci_check.
    check` 가 빨간 run 을 보고도 True 를 돌려주는 것과 같은 결). False 는 *못 본*
    회차 — IMAP 왕복이 깨졌거나, **한 통도 시각을 못 읽은** 회차다. 뒤엣것을
    True 로 흘리면 「묵은 것 없음」이라는 거짓 초록이 영구히 선다."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    try:
        rows = fetch()
    except Exception as e:                               # noqa: BLE001
        return False, f"임시보관함 조회 실패 — {e.__class__.__name__}: {e}"
    groups = mail_groups = group(rows)
    targets, shelf, others, unmeasured = pick(groups, now)
    if rows and unmeasured == len(mail_groups):
        # 전건이 시각 없음 = 재는 눈이 없어진 것. 알림 대신 배치 화면을 빨갛게.
        return False, (f"초안 {len(rows)}통 — 수신시각을 한 건도 못 읽었다"
                       " (gmail.py 의 Internal-Date 줄 확인)")
    tail = ""
    if unmeasured:
        tail += f" · 시각 못 읽음 {unmeasured}묶음"
    if len(rows) >= LIMIT:
        tail += f" · ⚠ 상한({LIMIT}) 도달 — 더 오래된 초안을 못 봤을 수 있다"
    title, body = digest(targets, shelf, others, now)
    if not title:
        return True, (f"초안 {len(rows)}통 — 이름 부를 회신 없음"
                      f"(재고 {shelf}·보고용 {others}){tail}")
    notify.emit("mail_draft", title, body=body, url=DRAFTS_URL, prio=3,
                about="임시보관함 초안", gist=title,
                # 날짜를 키에 넣어 하루 1건 — 같은 초안이 며칠 묵어도 매일
                # 한 번만 부른다(끝낼 때까지 조용해지지도 않는다).
                dedup=f"mail-draft-{now.astimezone().date().isoformat()}")
    return True, (f"초안 {len(rows)}통 — 묵은 회신 {len(targets)}건 알림"
                  f"(재고 {shelf}·보고용 {others}){tail}")
