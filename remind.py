#!/usr/bin/env python3
"""매일 08:30 — due·promised 가 오늘/내일인 미완료 이슈를 폰 1건 digest 로.
해당 없으면 무발송(무소음). 건별 알림 폭탄은 폭주 채널을 하나 더 만드는 것."""
import datetime as _dt
import sys

import auth
import notify
import pan_check
import tracker
import work
from config import OPS_SVC_BASE

MAX_TITLES = 5


def rows_for(conn):
    """알림 후보 행. `pick` 이 날짜로 거르기 **전**의 모집단이다.

    **보관 중인 것은 폰을 울리지 않는다**(이슈 #712). 「지금은 안 본다」고
    정해 치운 일이 매일 08:30 에 알림으로 되돌아오면 보관이 무의미하다 —
    화면에서만 숨고 알림은 그대로면 사람은 두 곳을 따로 치워야 한다."""
    arch, arch_day = tracker.archive_visible()
    return [dict(r) for r in conn.execute(
        "SELECT id, title, state, due, promised FROM issue_task"
        " WHERE state<>'done'" + arch, (arch_day,))]


def pick(rows, today):
    tomorrow = (_dt.date.fromisoformat(today) + _dt.timedelta(days=1)).isoformat()
    out = {"today": [], "tomorrow": []}
    for r in rows:
        if r["state"] == "done":
            continue
        dates = {r.get("due"), r.get("promised")}
        if today in dates:
            out["today"].append(r)
        elif tomorrow in dates:
            out["tomorrow"].append(r)
    return out


def digest(picked):
    n_t, n_m = len(picked["today"]), len(picked["tomorrow"])
    if not n_t and not n_m:
        return None
    titles = [r["title"] for r in picked["today"] + picked["tomorrow"]][:MAX_TITLES]
    more = n_t + n_m - len(titles)
    tail = f" 외 {more}건" if more > 0 else ""
    return f"오늘 {n_t} · 내일 {n_m} — " + ", ".join(titles) + tail


def main():
    # 주간 현황(google 플러그인 weekly_report.py)과 달리 실패를 알림으로 되돌리지 않는다 — 방금 실패한
    # 바로 그 채널로 실패를 알리려는 시도는 순환이다. 여기서 예외가 새면(DB 연결
    # 등) 그대로 위로 흘려보내 systemd 가 비정상 종료로 기록하게 둔다(journal).
    conn = tracker.connect()
    try:
        rows = rows_for(conn)
        text = digest(pick(rows, tracker.today_str()))
        # 새 타이머를 만들지 않는다 — 보존 정리를 이미 매일 도는 이 유닛에 얹는다.
        notify.prune(conn)
        # 일 표 정리는 부수 작업이다 — 실패해도 오늘의 마감 요약은 나가야 한다.
        try:
            work.prune(conn)
        except Exception as e:                                  # noqa: BLE001
            print(f"[remind] work 정리 실패: {e}", file=sys.stderr, flush=True)
        # 죽은 로그인 세션 행 정리(팀 콘솔 P3) — 조회 때 이미 거절되니 행만 치운다. 실패해도 요약은 나간다.
        try:
            auth.expire(conn)
        except Exception as e:                                  # noqa: BLE001
            print(f"[remind] 로그인 세션 정리 실패: {e}", file=sys.stderr, flush=True)
        failed = False
        if text is not None:
            # phone-say 서브프로세스를 걷어냈다 — 그것도 결국 같은 ntfy 를 친다.
            # **막힘은 실패가 아니다**(독립 리뷰 I2): 사람이 `마감`을 음소거하거나
            # 최소 중요도를 올리는 건 화면이 정상 제공하는 조작인데, 그걸 exit 1 로
            # 내면 issue-remind.service 가 매일 08:30 실패로 남는다.
            sent, gate = notify.emit_detail("remind", "오늘·내일 마감", body=text,
                                            url=f"{OPS_SVC_BASE}/issues",
                                            conn=conn)
            failed = not sent and not gate
        # 둘째 절 — 판 장부 점검(이슈 #1779 D7). 마감이 0건이어도 돈다. 부수 절이라 실패해도 종료 코드는 마감 절의
        # 규칙 그대로다(실패는 journal 에 남는다).
        try:
            pan_check.run(conn)
        except Exception as e:                                  # noqa: BLE001
            print(f"[remind] 판 장부 점검 실패: {e}", file=sys.stderr, flush=True)
        if failed:
            sys.exit(1)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
