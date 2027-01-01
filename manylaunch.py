"""이슈 여럿의 세션을 한 번에 띄우기(이슈 #20897 판 2, 설계서 `specs/2027-01-01-ideas-batch-20897-design.md` 4.5).

하나는 지금의 「세션 시작」(`issues.launch_new`)과 같다. 둘 이상을 그대로 다 띄우면 동시 상한과 계정 여유가 무너지므로, 빈자리만큼만 사람 띄우기로
지금 띄우고 나머지는 담당을 클로드로 두어 승인 대기열(`batch.fill_launch_queue`)에 맡긴다. 새 줄을 만들지 않는 까닭은 대기열이 이미 상한, 계정 여유,
처리량 단계, 팀 담당을 보기 때문이다.

`start` 는 사람이 누른 일의 끝이다. 뒤 스레드에서 부르면 그 스레드에 출처 `web` 이 심겨 있어야 한다(`tracker.set_src`) — 없으면 담당이 클로드로
확정되지 않고 팀 담당도 안 채워져 나머지가 영영 안 뜬다."""
import sqlite3
import sys
from typing import NamedTuple

import defaults
import issues
import launchgate
import pace
import repos
import sessguard
import tracker


class Seats(NamedTuple):
    """지금의 형편 — `state` 는 `ok`, `acct`(계정 여유가 없다), `slot`(API 자리가 없다), `stop`(처리량 단계가 멈춤), `off`(자동 발사를 껐다),
    `unknown`(산 세션 수를 못 셌다). `free` 는 지금 뜰 수고 모르면 None, `until` 은 계정 여유가 돌아오는 때(ISO, 모르면 빈 글)다."""
    state: str
    free: int | None
    until: str


TAKEN = "그새 다른 발사가 잡았거나 상태가 바뀌었다. 세션이 없으면 이슈에서 시작한다"
UNKNOWN = "앞서 띄우다 끊겨 세션이 떴는지 알 수 없다. 이슈에서 확인하고 시작한다"
GONE = "없는 이슈다"
NO_TEAM_AUTO = "이 관제소는 이 팀 이슈를 저절로 띄우지 않는다"
_LATER = {"acct": "acct", "stop": "stop"}           # 나중 것의 말 — 그 밖은 자리를 기다린다


def seats(conn, live=issues._UNSET, *, but=()) -> Seats:
    """지금 몇이 뜰 수 있나. `live` 는 이미 센 산 세션 수(None 은 못 셌다)고 안 주면 여기서 센다. `but` 은 앞줄로 안 셀 이슈다 — 띄우려는 것
    자신이 이미 대기열에 서 있으면(다시 만들기, 담당 기본값이 클로드) 제 앞을 막는다."""
    if defaults.get(conn, "launch.queue_cap") <= 0:
        return Seats("off", 0, "")
    if why := launchgate.acct_block(conn, "queue"):
        if launchgate.is_slot(why):
            return Seats("slot", 0, "")
        return Seats("acct", 0, launchgate.room_state(conn).resets_at or "")
    if live is issues._UNSET:
        live = issues._live_claude_active_count(conn)
    if live is None:
        return Seats("unknown", None, "")
    ahead = sum(1 for r in tracker.launch_queue(conn, limit=None) if r["id"] not in but)
    free = max(0, pace.tick_cap(conn, "queue", live, human=True) - live - ahead)
    return Seats("stop" if pace.level(conn) == "stop" else "ok", free, "")


def split(seats, n: int, first: int) -> tuple[int, int, int]:
    """세션을 띄울 `n` 건을 (지금, 나중, 안 뜸)으로 가른다. `first` 는 처음 묶음의 건수다 — 여럿에서 안 된 하나만 다시 만들 때 그 하나가 앞줄을
    앞지르지 않게 한다. 처음이 하나면 `seats` 를 안 본다."""
    if first == 1:
        return n, 0, 0
    if seats.state == "off":
        return 0, 0, n
    if seats.state not in ("ok", "stop"):
        return 0, n, 0
    now = min(n, seats.free)
    return now, n - now, 0


def start(conn, iids: list[int], first: int, told, *, took=None, mine=()) -> None:
    """만든 이슈 `iids` 의 세션을 띄우거나 대기열에 세우고 건마다 `told(번호, 말, 까닭)` 을 부른다. `first` 는 `split` 의 것이다.

    이슈를 진행으로 잡으면 띄우기 앞에서 `took(번호)` 를 부른다. 부른 쪽이 그것을 적어 두었다가, 말(`told`)을 못 듣고 죽은 이슈를 다음에 `mine` 으로
    도로 주면 세션이 안 뜬 것이 확실한 것만 다시 띄운다(`_dead`). 앞의 `start` 가 정말 끝났는지는 부른 쪽이 안다(`ideamake` 는 실행 잠금을 쥔다).

    말은 `live`(떴다), `wait`(자리를 기다린다), `acct`(계정 여유를 기다린다), `stop`(처리량 단계를 풀 때까지), `none`(세션 없이 만들었다),
    `norepo`(저장소가 없다), `fail`(띄우다 졌다)이다.

    하나가 지면 거기서 멈추고 남은 것은 대기열에 세운다 — 대개 까닭이 같아 이어 띄우면 같은 실패 기록이 건수만큼 쌓인다. 진 것도 열림에 담당
    클로드로 남아 다음 tick 이 한 번 더 띄운다. 떴는지 모르는 것만 진행에 두어 둘이 뜨지 않게 한다."""
    with tracker.manual_launch():
        todo = [iid for iid in iids if _ready(conn, iid, told, mine)]
        if not todo:
            return
        at = None if first == 1 else seats(conn, but=todo)
        now, _later, never = split(at, len(todo), first)
        if never:
            for iid in todo:
                told(iid, "none", "")
            return
        if first == 1:
            for iid in todo:
                told(iid, *_claimed(conn, iid, took, None, iid in mine))
            return
        rest = todo[now:]
        for n, iid in enumerate(todo[:now]):
            word, why = _claimed(conn, iid, took, mine=iid in mine)
            told(iid, word, why)
            if word in ("fail", "wait") and why != TAKEN:
                rest = todo[n + 1:]
                break
        _line_up(conn, rest, _LATER.get(at.state, "wait"), told)


def _ready(conn, iid, told, mine=()):
    """띄울 것인가 — 저장소가 없거나 이미 손을 떠난 이슈면 그 말을 하고 거짓이다."""
    row = tracker.get(conn, iid)
    if row is None:
        told(iid, "fail", GONE)
    elif not repos.repo_key_for(conn, iid):
        if row["owner"]:            # 담당이 클로드면 대기열이 집어, 저장소를 묻는 카드와 알림이 선다
            tracker.update(conn, iid, owner="")
        told(iid, "norepo", "")
    elif row["state"] == "open":
        return True
    elif iid in mine and row["state"] == "doing" and not tracker.sessions_for(conn, iid):
        if _dead(conn, iid):
            return True
        told(iid, "fail", UNKNOWN)
    else:
        told(iid, *_moved(conn, iid))
    return False


def _dead(conn, iid):
    """잡아 두고 띄우다 죽은 이슈의 세션이 안 뜬 것이 확실한가. 발사는 모두 명령 앞에서 일 표에 줄을 적으므로(`work.run`) 거절되거나 진 것 말고 줄이
    없으면 안 뜬 것이다. 일 표를 못 적고도 띄울 수는 있어 그 이름의 산 세션도 본다. 못 읽으면 모르는 것이다."""
    if issues.launching(iid) or conn.execute("SELECT 1 FROM work WHERE issue_id=? AND kind IN ('launch','session') AND state NOT IN ('refused','failed') LIMIT 1",
                                             (iid,)).fetchone():
        return False
    try:
        return not any((r.get("name") or "").startswith(f"#{iid} ") for r in sessguard.registry_rows())
    except sessguard.RegistryError:
        return False


def _moved(conn, iid):
    """열림이 아닌 이슈의 말 — 세션이 붙었으면 뜬 것이다(만든 뒤 콘솔이 죽어 다시 누른 경우가 여기다)."""
    return ("live", "") if tracker.sessions_for(conn, iid) else ("fail", TAKEN)


def _said(got):
    return ("live", "") if got.launched else ("wait" if got.waiting else "fail", got.why)


def _launch(conn, iid):
    try:
        return issues.launch_new(conn, iid)
    except Exception as e:  # noqa: BLE001 — 한 건의 예외가 남은 것을 못 세우게 하지 않는다. 예외 글에 본문이 섞일 수 있어 갈래 이름만 쓴다
        print(f"[여럿 띄우기] #{iid} 를 띄우다 멈췄다 — {type(e).__name__}", file=sys.stderr, flush=True)
        return issues.NewLaunch(False, "", f"띄우다 멈췄다({type(e).__name__})")


def _claimed(conn, iid, took=None, owner="claude", mine=False):
    """선점하고 띄운다 → (말, 까닭). 하나만 띄울 때는 담당을 안 바꾼다(`owner` 가 None). 발사는 길면 20초라, 그동안 담당만 클로드인 열린 이슈로 두면 tick 이 같은 것을 또 띄운다. 담당을 함께 적는 까닭은
    tick 이 담당이 클로드인 산 세션만 세기 때문이다 — 안 적으면 뜬 것을 못 세고 그 위에 더 띄운다."""
    row = tracker.get(conn, iid)
    rounds = len(tracker.sessions_for(conn, iid))
    if not (mine and row["state"] == "doing" and not rounds and _dead(conn, iid)):        # 앞서 잡아 둔 채 죽은 것은 이미 진행이다
        if not tracker.update(conn, iid, state="doing", **({"owner": owner} if owner else {}), expect={"state": "open", "owner": row["owner"]}):
            return _moved(conn, iid)
    if took:
        took(iid)
    got = _launch(conn, iid)
    if not got.launched and not got.unsure and not issues.launching(iid):
        issues._unclaim_open(conn, iid, row, rounds)
    return _said(got)


def _line_up(conn, iids, word, told):
    """담당만 클로드로 두어 대기열에 세운다. 세웠는데 대기열이 안 받는 이슈는 기다려도 안 뜨므로 까닭과 함께 `none` 이라고 말한다."""
    stood = []
    for iid in iids:
        try:
            ok = tracker.update(conn, iid, owner="claude", expect={"state": "open"})
        except sqlite3.Error as e:
            told(iid, "fail", f"대기열에 못 세웠다({type(e).__name__})")
            continue
        if ok:
            stood.append(iid)
        else:
            told(iid, *_moved(conn, iid))
    queue = {r["id"] for r in tracker.launch_queue(conn, limit=None)} if stood else ()
    for iid in stood:
        if iid in queue:
            told(iid, word, "")
        elif (row := tracker.get(conn, iid))["state"] != "open":        # 세우자마자 tick 이 집었다
            told(iid, word, "")
        else:
            told(iid, "none", issues._not_ready_reason(conn, row) if tracker.team_auto_here(conn, iid) else NO_TEAM_AUTO)
