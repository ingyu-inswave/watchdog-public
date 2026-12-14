"""임시보관함 오래된 초안 주간 정리(관제소 이슈 #2138) — 저장한 지 30일 넘은 초안을 휴지통으로.

**왜 자동으로 옮기나**: 임시보관함이 271건까지 쌓였다(#2137 실측). 같은 갈래의 옛판은 저장할 때
치우지만(`gmail.py save_draft`), 갈래 표지가 없는 초안과 다시 저장되지 않는 초안은 남는다. 사용자
결정(11-27)으로 30일 넘은 것은 매주 휴지통으로 옮기고 건수만 알린다. 휴지통은 30일 보관이라 되살릴
수 있고, 영구 삭제는 하지 않는다.

**나이는 저장 시각(INTERNALDATE)이다** — 초안은 Date 머리가 비어 있다(`mail_drafts` 머리말). 고르기와
이동은 `gmail.py prune-drafts` 하나가 하고(UID 로만, 전후 대조), 이 모듈은 그 결과를 읽어 알릴 뿐이다.

**체류 알림(`mail_drafts`)과의 관계**: 체류 알림은 7일 넘은 회신 초안을 「재고」로 세어 월요일에 한 번
부른다. 이 잡이 그보다 먼저(월 07:50 — 체류 알림은 08:20) 30일 넘은 것을 치우므로, 월요일 재고는
7~30일짜리만 남는다. 두 잡이 같은 초안을 두고 「보내라」와 「치웠다」를 같은 아침에 함께 말하지 않는다.
"""
import json
import subprocess

import google_gapi
import notify

GAPI_DIR = google_gapi.GAPI_DIR      # gmail.py 의 자리(판 F) — 맨 python3 으로 부른다

# 기준 일수. 화면에서 바꾸는 설정은 이 판 밖이다(이슈 #2138 「밖」).
OLDER_THAN_DAYS = 30

# IMAP 왕복 상한. 위 끝은 `batch.service` 의 `TimeoutStartSec=3min` 이다 — 한 회차의 잡이 모두 그 안에
# 들어야 해서 더 늘리지 못한다. 이동은 UID 마다 COPY·STORE 두 번이라 건수에 비례하는데(#2138 리뷰),
# 임시보관함은 #2137 정리 뒤 14통이고 한 주에 30일을 넘는 것은 몇 통이다. 끊기면 False 로 빨갛게 뜨고,
# 그때까지 옮긴 것은 휴지통에 있으며 남은 것은 다음 회차가 옮긴다.
TIMEOUT = 120

TRASH_URL = "https://mail.google.com/mail/u/0/#trash"


def _prune(days):
    """`gmail.py prune-drafts --yes --json` 의 결과 dict. 실패면 RuntimeError."""
    p = subprocess.run(
        ["python3", "gmail.py", "prune-drafts", "--older-than", str(days), "--yes", "--json"],
        capture_output=True, text=True, timeout=TIMEOUT, cwd=GAPI_DIR)
    if p.returncode != 0:
        tail = ((p.stderr or "") + "\n" + (p.stdout or "")).strip().splitlines()
        raise RuntimeError(tail[-1] if tail else f"종료코드 {p.returncode}")
    lines = (p.stdout or "").strip().splitlines()
    if not lines:
        raise RuntimeError("출력이 비었다")
    return json.loads(lines[-1])


def run(days=OLDER_THAN_DAYS):
    """배치 러너 — `(ok, 한 줄)`.

    이 잡은 옮기는 일을 하므로 `ok` 는 일이 됐는지다 — 옮길 것이 0건이어도 True, 조회·이동이
    깨졌으면 False(배치 화면이 빨갛게). 옮긴 건수가 0 이면 알리지 않는다(사용자 결정)."""
    try:
        res = _prune(days)
    except Exception as e:                               # noqa: BLE001
        return False, f"초안 정리 실패 — {e.__class__.__name__}: {e}"
    moved = int(res.get("moved") or 0)
    tail = f" · 수신시각 못 읽어 둔 것 {res['unmeasured']}통" if res.get("unmeasured") else ""
    if moved:
        notify.emit("mail_draft",
                    f"임시보관함에서 {days}일 넘은 초안 {moved}건을 휴지통으로 옮겼다",
                    body="휴지통에서 30일 동안 되살릴 수 있다.",
                    url=TRASH_URL, prio=3,
                    about="임시보관함 초안 정리",
                    gist=f"{days}일 넘은 초안 {moved}건을 휴지통으로 옮겼다")
    return True, (f"초안 {res.get('total', 0)}통 — {days}일 넘은 {moved}건 휴지통으로"
                  f"(남은 {res.get('left', 0)}통){tail}")
