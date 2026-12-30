"""flakyfix — 흔들리는 시험의 이슈를 세션에 맡기고, 수리 세션에게 그 이슈를 알린다(이슈 #20837).

이슈를 올리는 것은 `merge_worker._raise_flaky_issue` 다. 새 발사 길은 없다 — 판 밖 발사의 자리 대기(`판밖발사`·`wait:slot`)를 달면 10분 tick
(`batch.resume_on_slot`)이 그 길의 동시 상한, 계정 여유, 처리량 단계를 보고 띄우고 로그를 남긴다. 담당은 적지 않는다: 확정 담당은 사람과 이슈
정리자만 정하고(`tracker.OWNER_GATE_OPEN`), 이 워커가 적으면 제안으로만 남아 안 뜬다.
"""
import time

import defaults
import tracker

ACROSS_AT = 2                   # 서로 다른 이슈의 요청 이만큼을 흔든 시험이 「여러 요청을 흔든 시험」이다
DAY_MAX = 2                     # 하루에 맡기는 수. 되풀이 막이라 코드 상수다
HANDED_EV = "flaky_handed"


def hand_over(conn, since):
    """여러 이슈의 요청을 흔든 시험의 이슈를 세션에 맡긴다 → 맡긴 번호들. 머지 워커 `--tick` 의 한 단계다.
    설정 `flaky.launch` 가 「등록만」이면 아무것도 안 한다. 오늘 이미 DAY_MAX 개를 맡겼으면 나머지는 내일 차례다.

    `since` 뒤의 흔들림만 센다. 오래된 것부터, 자리 대기가 띄울 수 있는 이슈(`batch.slot_waiters` — 열린 S, 담당 없음, 세션이 붙은 적 없음)만
    맡긴다. 예약과 보관, `hold:`·`wait:` 태그가 있는 것도 뺀다 — 안 뜰 것이 하루 몫을 쓰지 않게. 팀으로 올린 이슈는 안
    맡긴다 — 담당과 띄우기는 팀이 정한다. 이슈마다 한 번만 맡긴다: 발사가 실패하면 자리 대기가 표식을 떼고 사람에게 넘기는데, 다시 맡기면 날마다 같은 실패가 하루 몫을 먹어 뒤 이슈가 못 뜬다."""
    if defaults.get(conn, "flaky.launch") != "launch":
        return []
    done = len(tracker.events(conn, limit=DAY_MAX, kinds=(HANDED_EV,), since=time.strftime("%Y-%m-%dT00:00:00")))
    arch, arch_day = tracker.archive_visible()
    rows = conn.execute(
        "SELECT issue_task.id, issue_task.tags, f.repo, f.test FROM merge_flaky_issue f JOIN issue_task ON issue_task.id = f.issue_id"
        " WHERE state='open' AND owner='' AND size='S' AND is_req=0 AND resv_at=''" + arch +
        " AND NOT EXISTS (SELECT 1 FROM session_event e WHERE e.issue_id=issue_task.id AND e.kind=?)"
        f" AND {tracker.mine_clause(conn, 'issue_task.id')} ORDER BY issue_task.id", (arch_day, HANDED_EV)).fetchall()
    handed = []
    for r in rows:
        if done >= DAY_MAX:
            break
        iid = r["id"]
        g = next(iter(tracker.merge_flaky_since(conn, since, repo=r["repo"], test=r["test"])), None)
        if g is None or len(g["issues"]) < ACROSS_AT or tracker.sessions_for(conn, iid):
            continue
        if any(t.startswith(("hold:", "wait:")) for t in (r["tags"] or "").split(",")):
            continue
        tracker.add_issue_tag(conn, iid, tracker.SPAWN_TAG)
        if not tracker.add_issue_tag(conn, iid, tracker.WAIT_SLOT_TAG):
            continue                          # 그새 닫혔거나 다른 부름이 먼저 맡겼다
        done += 1
        tracker.add_event(conn, HANDED_EV, iid)
        tracker.add_log(conn, iid, f"[흔들린 시험] 서로 다른 이슈의 요청 {len(g['issues'])}개를 흔들어 세션에 맡겼다(오늘 {done}/{DAY_MAX}) — "
                                   "자리가 나면 관제소가 띄운다. 끄는 곳은 설정 「여러 요청을 흔든 시험의 이슈」다")
        handed.append(iid)
    return handed


def owner_of(conn, repo, test):
    """그 시험에 올린 이슈의 지금 번호 — 팀으로 올렸으면 팀 번호다(옛 행은 닫힌 채 남는다). 올린 적이 없으면 None."""
    iid = tracker.merge_flaky_issue(conn, repo, test)
    if iid is None:
        return None
    import teampromote     # 지연 import — 이슈가 올라간 시험만 묻는다
    return teampromote.promoted_to(conn, iid) or iid


def fixed_at(conn, repo, test, prev):
    """앞 이슈 `prev`(`owner_of`)의 일이 끝난 때 → 시각 글. 아직이면 None — 열려 있거나, 닫혔어도 고침이 머지 큐에 서 있다. 닫힌 때와 고침이 들어간
    때 가운데 늦은 쪽이다: 닫기가 착지보다 앞서는 것이 보통이라, 그 사이에 흔들린 것은 이미 고친 시험이다. 지운 이슈면 올린 때를 낸다."""
    was = tracker.get(conn, prev)
    if was is None:
        return conn.execute("SELECT at FROM merge_flaky_issue WHERE repo=? AND test=?", (repo, test)).fetchone()[0]
    if was["state"] != "done":
        return None
    reqs = [r for i in {prev, tracker.merge_flaky_issue(conn, repo, test)} for r in tracker.merge_reqs_for(conn, i)]
    if any(r["state"] in tracker.MERGE_OPEN_STATES for r in reqs):
        return None
    return max([was["done_at"] or was["updated"], *(r["updated"] for r in reqs if r["state"] == "merged")])


def known(conn, repo, names, but=0):
    """진 시험 `names` 가운데 열린 이슈가 이미 맡은 것 → [(시험, 이슈 번호)]. 이슈 `but` 이 맡은 것은 뺀다(그 이슈의 수리 세션이다)."""
    out = []
    for name in dict.fromkeys(names):
        iid = owner_of(conn, repo, name)
        if iid is None or iid == but:
            continue
        iss = tracker.get(conn, iid)          # 지운 이슈는 None 이다
        if iss is not None and iss["state"] != "done":
            out.append((name, iid))
    return out
