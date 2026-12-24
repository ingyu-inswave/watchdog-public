#!/usr/bin/env python3
"""매일 08:30 — due·promised 가 오늘/내일인 미완료 이슈를 폰 1건 digest 로.
해당 없으면 무발송(무소음). 건별 알림 폭탄은 폭주 채널을 하나 더 만드는 것.

같은 실행이 다시 챙길 날이 돌아온 이슈를 한 장으로 알린다(`_recheck`, 이슈 #20147)."""
import datetime as _dt
import sys

import notify
import pan_check
import recheck
import tracker
import work
from config import OPS_SVC_BASE

MAX_TITLES = 5
# 다시 챙길 날 알림이 막혀도 날을 옮기지 않는 게이트 — 시스템이 고른 것(`retract.SYSTEM_GATES`)에서 조용시간을 뺐다. 조용시간은
# 사람이 정한 시간대라 그날 것을 다음 날 또 담지 않는다(음소거와 같다).
RECHECK_RETRY_GATES = ("burst", "backoff", "dedup")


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


def _recheck(conn, today=None):
    """다시 챙길 날 절 — 그날 아침 알림(이슈 #20147, 규칙 파). 마지막으로 보낸 날(`recheck.SENT_KEY`) 뒤에 돌아와 아직 안 챙긴
    이슈를 한 장에 담는다 — 여럿이어도 한 장, 한 번 담은 이슈는 다음 날 또 안 울린다. 관제소가 꺼져 있던 날 것은 켜진 뒤 첫 실행이
    함께 담는다(`issue-remind.timer` 의 `Persistent=true` — 새 타이머는 없다).

    마지막 날은 보낼 것이 없었을 때와, 보냈거나 사람이 고른 게이트(조용시간·음소거·최소 중요도 등)에 막혔을 때 오늘로 옮긴다 —
    사람이 「보내지 마라」고 한 것이라 다음 날 다시 담지 않는다. 시스템이 막은 것(`RECHECK_RETRY_GATES` — 몰림·간격 늘림·dedup)과
    게이트를 지났는데 못 보낸 것은 그대로 두어 다음 실행이 다시 담는다. 몰림·간격 늘림은 `emit_detail` 이 `(True, 사유)` 를
    돌려주지만 폰에는 안 나갔다. 폰에 실제로 나갔나를 돌려준다."""
    today = today or tracker.today_str()
    last = tracker.setting_get(conn, recheck.SENT_KEY, "")
    n = recheck.notice(tracker.recheck_to_notify(conn, last, today), today)
    if n is None:
        tracker.setting_set(conn, recheck.SENT_KEY, today)
        return False
    sent, gate = notify.emit_detail("recheck", n["title"], body=n["body"], url=OPS_SVC_BASE + n["path"],
                                    issue_id=n["issue_id"], dedup=f"recheck:{today}", refs=n["refs"], conn=conn,
                                    # 한 건이면 이슈에서 `#N <제목>` 을 손질이 짓고, 여럿이면 묶음 제목이 대상이다
                                    about="" if n["issue_id"] else "다시 챙길 날",
                                    gist=f"{'챙길 차례' if n['issue_id'] else n['title']} — {n['body']}")
    if gate in RECHECK_RETRY_GATES:
        return False
    if sent or gate:
        tracker.setting_set(conn, recheck.SENT_KEY, today)
    return bool(sent) and not gate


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
        failed = False
        if text is not None:
            # phone-say 서브프로세스를 걷어냈다 — 그것도 결국 같은 알림 길을 탄다.
            # **막힘은 실패가 아니다**(독립 리뷰 I2): 사람이 `마감`을 음소거하거나
            # 최소 중요도를 올리는 건 화면이 정상 제공하는 조작인데, 그걸 exit 1 로
            # 내면 issue-remind.service 가 매일 08:30 실패로 남는다.
            sent, gate = notify.emit_detail("remind", "오늘·내일 마감", body=text,
                                            url=f"{OPS_SVC_BASE}/issues",
                                            conn=conn, about="마감 요약", gist=text)
            failed = not sent and not gate
        # 다시 챙길 날 절(이슈 #20147) — 마감이 0건이어도 돈다. 부수 절이라 실패는 journal 에만 남는다.
        try:
            _recheck(conn)
        except Exception as e:                                  # noqa: BLE001
            print(f"[remind] 다시 챙길 날 알림 실패: {e}", file=sys.stderr, flush=True)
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
    import owner
    owner.require("이슈 다시 알리기")       # 관제소가 다른 PC 로 간 뒤에도 남은 유닛이 알림을 한 번 더 보내지 않게
    main()
