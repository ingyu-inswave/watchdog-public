"""빼기 — 작업자가 세션을 그만 받게 하고 거기 놓은 것을 거둔다(이슈 #20676 판 7, 설계서 3.2절).

    새 발사 막기 → 산 세션 기다리기 → 저장소의 집 옮기기와 마지막 커밋 → (여기부터 못 물린다) 로그인 → 다리 끊기 → 「무거운 실행만」으로 두거나 등록에서 지운다

걸음은 5분 점검(`tend`)과 단추가 띄운 새 프로세스(`kick`)가 민다(`go`). 한 번에 하나다.

- **상태는 등록 행의 `pc.leaving` 하나다**(`read`). 무엇을 했나를 따로 안 적는다: 걸음마다 지금 모습을 새로 보고 남은 것을 한다. 그래서 어디서 죽어도 다음 회차가
  잇고, 다 된 걸음 뒤에 세션이 또 떴으면(머지 수리) 거기부터 다시 기다린다.
- **거두기 앞(`_cut`)까지는 취소가 된다.** 그 한 트랜잭션에서 세션과 집과 머지 요청이 남지 않았나를 다시 보고 받는 일을 `run` 으로 낮춘다. 그 뒤에 로그인을 거두고 `pclink.drop` 이
  허가와 거울을 걷는다. 다 걷기 전에 죽거나 그 PC 가 안 닿으면 `leaving` 이 남아 5분마다 다시 걷는다. 지울 행도 다 걷은 뒤에 지운다.
- **모르는 것은 끝난 것이 아니다.** 닿지 않는 PC 에서는 아무것도 안 거두고 기다린다. 세션을 한 번도 안 맡은 PC 는 볼 것이 없어 닿지 않아도 지나간다.
- **「그래도 뺀다」(`force`)는 그 PC 에 아무것도 안 한다.** 이 PC 의 것만 걷고 행을 지운다. 작업 허가는 그대로 두어 저절로 묵는다: 끊긴 PC 의 배경 세션을 다음 도구 앞에
  세우는 것이 그 파일이고(`permit.look`), 지우면 옮겨 간 이슈의 옛 세션까지 다시 돈다. 고른 뒤에도 끊기 앞에 그 PC 가 돌아오면 보통 걸음으로 간다.
- **모두 끝난 것을 봤으면** `tracker.PC_LEFT` 에 그때를 적는다. 거기서 돈 이슈의 다음 회차는 그 PC 를 안 기다리고 새로 고른다(`sessguard._bound`).
- **로그인**은 못 물리게 된 뒤, 다리가 아직 이어져 있을 때 그 PC 에 부탁해(`acct` 의 `clear`) 관제소가 보낸 것만 거둔다. 거기서 사람이 한 것, 보냈다는 표시가 없는 것, 닿지 않거나 못 거둔 것은
  칠 명령을 보이고, 사람이 지웠다고 할 때까지 `LOGIN` 에 남겨 둔다. 행이 지워져도 남는다.

`view` 는 화면이 그릴 것을 낸다. 요청 안에서 불러도 된다: 상태 파일과 DB 만 읽는다."""
import contextlib
import datetime
import fcntl
import json
import os
import re
import shlex
import sqlite3
import subprocess
import sys
import threading
import time
import traceback

import owner
import pcs
import wdhome
from pcs import Refused

LOGIN = "pc.login_left."        # `setting` 의 열쇠 머리 — 뺀 PC 에 남겨 둔 로그인 `{"at", "ssh"}`
LOCK = "pc-leave.lock"
BUSY_SEC = (5, 20)              # 그 PC 가 토큰을 갱신하거나 계정을 바꾸는 중이라 로그인을 못 거뒀을 때 다시 묻기 앞에 쉬는 시간들
WAIT_SEC = 900                  # 단추의 프로세스가 도는 회차를 기다리는 가장 긴 시간
PULL_SEC = 300                  # 저장소 하나의 마지막 받기
TEND_SEC = 300                  # 5분 점검이 부른 회차가 새 걸음을 시작하는 시간 — 넘기면 다음 점검이 잇는다
LATER = "이번 점검의 시간을 다 썼다 — 다음 점검이 잇는다"
HOWS = ("wait", "move")
NO_MOVE = "지금 멈추고 다른 PC 에서 이어 가게 하는 것은 아직 안 된다 — 끝나기를 기다리거나 그 세션에서 멈춘다"


# ── 행의 칸 ─────────────────────────────────────────────────────────────────

def read(row):
    """`pc.leaving` → 사전, 빼는 중이 아니면 None. `at` 시작한 때, `by` 누가, `how` 는 `HOWS`, `del` 은 끝나면 지우나, `homes` 는 시작할 때 거기 있던 집, `cut` 은 거두기
    시작한 때(0 이면 아직), `force` 는 「그래도 뺀다」, `bare` 는 작업 허가를 준 적이 없나, `hand` 는 사람이 그 PC 의 허가를 지웠다고 했나, `told` 는 못 가게 된 머지 요청을 넘겼나, `step`·`why` 는 지난 회차가 멈춘 걸음과 까닭, `said` 는 그때다.
    `login` 은 로그인을 거둔 답 `{"left": 남았나(None 이면 못 거뒀거나 모른다), "said"}` 이고 아직 안 물었으면 None 이다."""
    raw = (row or {}).get("leaving")
    if not raw:
        return None
    try:
        got = json.loads(raw)
    except (TypeError, ValueError):
        got = None
    got = got if isinstance(got, dict) else {}
    return {"at": 0, "by": "", "how": "wait", "del": False, "homes": [], "cut": 0, "force": False, "bare": False, "hand": False, "told": False, "step": "", "why": "", "said": 0, "login": None, **got}


def _put(conn, row, state):
    """칸을 고친다 → 됐나. 그사이 바뀌었으면(취소) 안 고친다. 커밋하지 않는다."""
    text = json.dumps(state, ensure_ascii=False) if state else ""
    return conn.execute("UPDATE pc SET leaving=? WHERE name=? AND leaving=?", (text, row["name"], row["leaving"])).rowcount == 1


@contextlib.contextmanager
def _tx(conn):
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def _homes(conn, name):
    return [r[0] for r in conn.execute("SELECT key FROM repo WHERE home=? ORDER BY key", (name,))]


# ── 사람이 하는 것 ──────────────────────────────────────────────────────────

def can_move():
    """「지금 옮긴다」가 되나. 그 몸통은 `pcmove.leave_all(conn, pc)` 이다 — 그 PC 의 산 세션을 멈추고 다른 PC 에서 잇고, 남은 까닭(없으면 빈 글)을 돌려준다."""
    import pcmove
    return callable(getattr(pcmove, "leave_all", None))


def _far(conn, name):
    row = pcs.get(conn, name)
    if row is None:
        raise Refused(f"그런 PC 가 없다 — {name}")
    if row["ssh"] == "local":
        raise Refused("관제소가 도는 PC 는 뺄 수 없다")
    return row


def start(conn, name, *, how="wait", delete=False, by="", now, commit=True):
    """세션을 그만 받게 한다. 이미 빼는 중이면 고른 것만 바꾼다. 거두기 시작했으면 `how` 는 뜻이 없고 끝난 뒤 지울지만 듣는다. `commit=False` 면 부르는 쪽의 쓰기와
    한 트랜잭션에 든다."""
    if how not in HOWS:
        raise Refused("도는 세션은 wait(끝나기를 기다린다)나 move(지금 옮긴다)여야 한다")
    if how == "move" and not can_move():
        raise Refused(NO_MOVE)
    with _tx(conn) if commit else contextlib.nullcontext():
        row = _far(conn, name)
        got = read(row)
        if got is None and row["jobs"] != "session":
            raise Refused(f"{_josa(name, '은', '는')} 세션을 받는 PC 가 아니다")
        got = got or {"at": int(now), "by": by, "homes": _homes(conn, name), "cut": 0, "force": False}
        _put(conn, row, {**got, "how": how, "del": bool(delete)})


def cancel(conn, name):
    """그만둔다 → 사람에게 할 말. 거두기 시작한 뒤에는 `Refused` 다."""
    with _tx(conn):
        row = _far(conn, name)
        got = read(row)
        if got is None:
            raise Refused(f"{_josa(name, '은', '는')} 정리하는 중이 아니다")
        if got["cut"]:
            raise Refused(f"{name} 의 로그인과 다리를 이미 거두기 시작했다 — 정리가 끝난 뒤 다시 더한다")
        _put(conn, row, None)
        moved = _moved(conn, name, got)
    return f"{_josa(name, '이', '가')} 다시 세션을 받는다" + (f". {_homes_said(moved)}" if moved else "")


def force(conn, name, *, by="", now):
    """「그래도 뺀다」 → 사람에게 할 말. 그 PC 는 안 건드리고 등록을 지운다. 저장소의 집이거나, 거기서 세션이 도는 것이 보이면 `Refused` 다."""
    with _tx(conn):
        row = _far(conn, name)
        got = read(row)
        if got is None:
            if row["jobs"] != "session":
                raise Refused(f"{_josa(name, '은', '는')} 세션을 받는 PC 가 아니다 — 그냥 지운다")
            got = {"at": int(now), "by": by, "how": "wait", "homes": _homes(conn, name), "cut": 0}
        if why := _force_stuck(conn, name):
            raise Refused(why)
        _put(conn, row, {**got, "del": True, "force": True})
    stay = stranded_said(stranded(conn, name))
    return f"{_josa(name, '을', '를')} 등록에서 지운다. 거기 남은 것은 사람이 거둔다" + (f". 저절로 못 가게 되는 머지가 있어 이슈마다 알린다: {stay}" if stay else "")


def plan(conn, name, *, delete=False, forced=False):
    """빼면 무엇을 거두고 무엇이 남나 → 사람이 읽을 줄들. 아무것도 안 바꾼다. 못 빼는 PC 면 `Refused` 다."""
    row = _far(conn, name)
    if row["jobs"] != "session" and read(row) is None:
        raise Refused(f"{_josa(name, '은', '는')} 세션을 받는 PC 가 아니다")
    if forced and (why := _force_stuck(conn, name)):
        raise Refused(why)
    got, hand, homes, stay = _sessions(conn, name), _by_hand(name, row["ssh"]), _homes(conn, name), stranded(conn, name)
    if forced:
        out = [f"{_josa(name, '을', '를')} 등록에서 지운다. {name} 에는 아무것도 안 하고, 이 PC 의 다리와 거울만 거둔다", "남는 것과 칠 명령:"]
        left = [hand["login"], *([] if got["never"] else [hand["stop"], hand["permit"]]), hand["owner"]]
    else:
        n = len(got["live"]) + got["sent"]
        going = f"{got['lost']}. 다시 닿을 때까지 기다린다" if got["lost"] and not got["never"] else f"{n}개가 끝나기를 기다린다" if n else "없다"
        out = [f"{_josa(name, '이', '가')} 새 세션을 안 받고, 차례대로 거둔다:", f"- 도는 세션 — {going}",
               "- 저장소의 집 — " + (f"다른 PC 로 옮긴다({', '.join(homes)})" if homes else "없다"),
               "- 관제소가 보낸 Claude 로그인", "- 다리와 작업 허가와 거울" + (", 그 뒤 등록에서 지운다" if delete else ". 등록은 남아 무거운 실행만 받는다"), "남는 것과 칠 명령:"]
        left = [{**hand["login"], "note": f"거기서 따로 한 로그인과 못 거둔 것이다. {hand['login']['note']}"}, hand["owner"]]
    for i in left:
        out += [f"- {i['text']} — {i['note']}", f"  $ {i['ssh']}"]
    if stay:
        out.append(("저절로 못 가게 되는 머지: " if forced else "먼저 끝나거나, 저절로 못 가게 되는 머지: ") + stranded_said(stay))
    return out


def _force_stuck(conn, name):
    """「그래도 뺀다」를 못 하는 까닭."""
    if homes := _homes(conn, name):
        return f"{', '.join(homes)} 의 집이 {name} 에 있다 — 지우면 그 저장소의 머지가 갈 곳이 없다. 집을 먼저 옮긴다"
    seen = _sessions(conn, name)
    if seen["fresh"] and (n := len(seen["live"]) + seen["sent"]):
        return f"{name} 에서 세션 {n}개가 돌고 있다 — 끝나면 보통 걸음으로 빠진다"
    return ""


def permit_gone(conn, name):
    """사람이 그 PC 에서 작업 허가를 지웠다 — 더 안 묻고 나머지만 거둔다. 끊기 앞에는 `Refused` 다: 다리가 곧 새 허가를 적는다."""
    with _tx(conn):
        row = _far(conn, name)
        got = read(row)
        if not got or not got["cut"]:
            raise Refused(f"{_josa(name, '은', '는')} 다리를 끊은 PC 가 아니다")
        _put(conn, row, {**got, "hand": True})


def login_gone(conn, name):
    """사람이 그 PC 의 로그인을 지웠다(또는 그대로 두기로 했다). 남긴 것이 없었으면 거짓."""
    n = conn.execute("DELETE FROM setting WHERE key=?", (LOGIN + name,)).rowcount
    conn.commit()
    return bool(n)


def rejoined(conn, name, ssh):
    """같은 PC 에 다시 세션을 맡긴다 — 남겨 둔 로그인은 이제 쓰는 것이다. 커밋하지 않는다."""
    row = conn.execute("SELECT value FROM setting WHERE key=?", (LOGIN + name,)).fetchone()
    with contextlib.suppress(ValueError, LookupError, TypeError):
        if row and json.loads(row[0])["ssh"] == ssh:
            conn.execute("DELETE FROM setting WHERE key=?", (LOGIN + name,))


# ── 지금의 모습 ─────────────────────────────────────────────────────────────

def _josa(name, a, b):
    from repo_state import josa         # 함수 안 — 조사 도우미만 쓴다
    return josa(name, a, b)


def _sessions(conn, name):
    """→ `{"lost": 지금 못 보거나 일을 못 시키는 까닭, "fresh": 산 목록이 지금 것인가(부탁의 길이 닫혀도 참일 수 있다), "live": [배경 세션의 행], "terms": 사람 터미널의 수, "sent": 떴는지 아직 모르는 띄우기의 수, "never": 세션을 맡은 적이 없나}`.
    사람 터미널은 안 기다린다: 작업 허가가 없어도 안 멈추고, 언제 닫힐지 모른다."""
    import mirror
    import sessguard
    import tracker
    since = (datetime.datetime.now() - datetime.timedelta(seconds=sessguard.SEEN_SEC)).isoformat(timespec="seconds")
    got = mirror.live(name)
    rows = [r for r in got.rows or () if not r.get("spare")]
    live = [r for r in rows if r.get("kind") != "interactive"]
    seen = {r.get("bg") or (r.get("sid") or "")[:8] for r in rows}
    going = tracker.spawning_on(conn, name, since)
    sent = len({bg or f"#{i}" for i, bg, over in going if not (over and bg in seen)} | {r["bg_id"] for r in tracker.sessions_started_on(conn, name, since)} - seen - {""})
    never = got.rows is None and not going and not any(conn.execute(f"SELECT 1 FROM {t} WHERE pc=? LIMIT 1", (name,)).fetchone() for t in ("issue_session", "bg_launch"))
    lost = sessguard.away_why(name) or got.lost and (sessguard.lost_why(name) or f"{_josa(name, '이', '가')} 닿지 않는다") or ""       # 목록을 읽은 뒤에 이어졌으면 그 목록은 옛것이다
    return {"lost": lost, "fresh": not got.lost, "live": live, "terms": len(rows) - len(live), "sent": sent, "never": never}


def _requests(conn, name):
    """그 PC 의 브랜치를 아직 쓰는 머지 요청의 번호들."""
    import tracker
    marks = ",".join("?" * len(tracker.MERGE_OPEN_STATES))
    return [r[0] for r in conn.execute(f"SELECT id FROM merge_request WHERE pc=? AND state IN ({marks}) ORDER BY id", (name, *tracker.MERGE_OPEN_STATES))]


def stranded(conn, name):
    """그 PC 를 빼면 저절로 못 가는 머지 요청 → `[(요청 행, 수리를 기다리나)]`. 아직 안 끝난 요청은 「그래도 뺀다」 때만 남는다(보통 걸음은 기다린다). 진 요청은 수리가
    보류 중인 것만이다: 수리는 브랜치가 있는 PC 에서 뜨는데 거기에는 더 안 뜬다."""
    import tracker
    rows = [dict(r) for r in conn.execute("SELECT * FROM merge_request WHERE pc=? ORDER BY id", (name,))]
    out = [(r, False) for r in rows if r["state"] in tracker.MERGE_OPEN_STATES]
    if failed := [r for r in rows if r["state"] == "failed"]:
        import merge_worker
        sweeps = merge_worker.held_sweeper(rows)
        out += [(r, True) for r in failed if sweeps(r) and (tracker.get(conn, r["issue_id"]) or {}).get("state") != "done" and merge_worker._held(conn, r)]
    return out


def stranded_said(got):
    """`stranded` 의 답을 한 줄로, 없으면 빈 글."""
    return " · ".join(f"#{r['issue_id']} {r['branch']} 의 머지 {'수리' if repair else '요청'}(큐 {r['id']})" for r, repair in got)


def _hand_over(conn, name, got):
    """못 가게 된 머지 요청을 사람에게 한 번 넘긴다: 이슈마다 로그 한 줄과 알림 하나. 로그와 「넘겼다」는 표시가 한 트랜잭션이고 알림이 그 앞이다 — 사이에 죽으면 다시
    하는데, 같은 알림은 `dedup` 이 거른다."""
    if got["told"] or not (left := stranded(conn, name)):
        return
    import merge_worker
    import tracker
    lines = []
    for r, repair in left:
        lines.append((r, f"[PC 빼기] {r['branch']}(큐 {r['id']}) — " + (f"머지 수리를 할 {_josa(name, '을', '를')} 빼서 저절로 안 뜬다. " if repair else f"{name} 에서 올린 요청인데 그 PC 를 빼서 저절로 안 간다. 머지 큐에서 취소하고, ")
                      + f"이슈를 다시 띄워 다른 PC 에서 이어 올린다. 관제소가 마지막으로 받은 커밋은 refs/pc/{name}/heads/{r['branch']} 에 있다"))
        merge_worker._notify(r, "뺀 PC 의 머지", lines[-1][1], dedup=f"pc-leave:{name}:{got['at']}:{r['id']}", about="",
                             gist=f"{_josa(name, '을', '를')} 빼서 머지 {'수리가 저절로 안 뜬다' if repair else '요청이 저절로 안 간다'} — 이슈를 다시 띄워 이어 올린다")
    with _tx(conn):
        row = pcs.get(conn, name)
        if (now := read(row)) and _put(conn, row, {**now, "told": True}):
            for r, text in lines:
                tracker.add_log(conn, r["issue_id"], text, commit=False)


def _busy(conn, name):
    """거두기 앞에 기다릴 것 → `(걸음, 까닭)`. 없으면 `("", "")`."""
    seen = _sessions(conn, name)
    if seen["lost"] and not seen["never"]:
        return "sessions", f"{_josa(name, '이', '가')} 닿지 않아 세션이 도는지 모른다 — 다시 닿으면 이어서 한다"
    if seen["live"] or seen["sent"]:
        return "sessions", " · ".join(x for x in (seen["live"] and f"{len(seen['live'])}개가 끝나기를 기다린다", seen["sent"] and f"방금 띄운 {seen['sent']}개가 떴는지 기다린다") if x)
    if homes := _homes(conn, name):
        return "homes", f"{', '.join(homes)} 의 집이 아직 {name} 이다"
    if ids := _requests(conn, name):
        return "homes", f"머지 요청 {', '.join(map(str, ids))} 이 {name} 의 브랜치를 아직 쓴다 — 끝나거나 취소하면 이어서 한다"
    return "", ""


# ── 걸음 ────────────────────────────────────────────────────────────────────

def _spent(until):
    return until is not None and time.monotonic() >= until


def push(name, until=None):
    """`name` 을 갈 수 있는 데까지 민다. 못 간 까닭은 행에 적는다. `until`(`time.monotonic`)을 넘기면 새 걸음을 시작하지 않는다."""
    import tracker
    with contextlib.closing(tracker.connect()) as conn:
        row = pcs.get(conn, name)
        got = read(row)
        if got is None:
            return
        if not got["cut"]:
            step, why = _force(conn, row) if got["force"] and _sessions(conn, name)["lost"] else _clear(conn, row, got, until)
            if why:
                _say(conn, name, step, why)
                return
    _take_back(name)


def _clear(conn, row, got, until=None):
    """세션을 비우고 집을 옮기고 마지막 커밋까지 받은 뒤 끊는다 → 멈춘 `(걸음, 까닭)`."""
    name = row["name"]
    if can_move():
        import pcmove
        if (got["how"] == "move" or pcmove.owes(conn, name)) and (why := pcmove.leave_all(conn, name)):
            return "sessions", why
    step, why = _busy(conn, name)
    if step == "sessions":
        return step, why
    for key in _homes(conn, name):
        if _spent(until):
            return "homes", LATER
        if why := _rehome(conn, key, name):
            return "homes", why
    step, why = _busy(conn, name)
    if why:
        return step, why
    if why := _gather(conn, name, until):
        return "homes", why
    return _cut(conn, name)


_pause = time.sleep


def _take_login(name):
    """그 PC 에 관제소가 보낸 로그인을 거둔다 → `read` 의 `login`. 여러 번 해도 같다. 잠금에 걸린 거절만 다시 묻는다."""
    import errand
    for rest in (*BUSY_SEC, None):
        try:
            got = errand.call(name, "acct", {"op": "clear"})
            return {"left": bool(got["left"]), "said": str(got["said"])}
        except errand.Refused as e:
            if e.code != "busy" or rest is None:
                break
            _pause(rest)
        except (errand.Unsure, LookupError, TypeError):
            break
    return {"left": None, "said": ""}


def _login(name):
    """로그인 걸음 — 답을 적고 남겨 둔 로그인의 표(`LOGIN`)를 맞춘다. 못 들었으면 `_cut` 이 적은 표가 그대로 선다."""
    import tracker
    took = _take_login(name)
    with contextlib.closing(tracker.connect()) as conn, _tx(conn):
        row = pcs.get(conn, name)
        if got := read(row):
            _put(conn, row, {**got, "login": took, "step": "link"})
            if took["left"] is False:
                conn.execute("DELETE FROM setting WHERE key=?", (LOGIN + name,))
            elif took["left"]:
                _leave_login(conn, row)


def _leave_login(conn, row, **more):
    import tracker
    conn.execute(tracker._SETTING_PUT, (LOGIN + row["name"], json.dumps({"at": int(time.time()), "ssh": row["ssh"], **more}), tracker._now()))


def _force(conn, row):
    if why := _force_stuck(conn, row["name"]):
        return "homes" if _homes(conn, row["name"]) else "sessions", why
    return _cut(conn, row["name"], away=True)


def _rehome(conn, key, name):
    """`key` 의 집을 `name` 에서 옮긴다 → 못 옮긴 까닭. 지금 맡을 수 있는 다른 세션 PC 를 차례대로 묻고, 없으면 관제소 PC 다. 집이 못 떠나는 까닭(도는 머지)이면 어디에도
    안 묻는다."""
    import farside
    import gather
    import pcready
    import repohome
    import sessguard
    now, whys = time.time(), []
    try:
        if stuck := repohome.show(conn, key)["stuck"]:
            return stuck[0]
        for to in [*(r["name"] for r in pcs.rows(conn) if r["jobs"] == "session" and r["ssh"] != "local" and r["name"] != name and not r["leaving"]
                     and not pcs.is_off(r, now) and not sessguard.away_why(r["name"]) and pcready.takes(r["name"], key)[0]), gather.hub_name()]:
            try:
                repohome.change(conn, key, to)
                return ""
            except repohome.Refused as e:
                whys.append(str(e))
    except repohome.Refused as e:
        return str(e)
    except (farside.Trouble, sessguard.RegistryError) as e:
        return f"{key} 의 집을 못 옮겼다({getattr(e, 'why', None) or e})"
    return f"{key} 의 집을 받을 PC 가 없다 — " + " / ".join(dict.fromkeys(whys))


def _gather(conn, name, until=None):
    """그 PC 의 마지막 커밋까지 관제소가 받는다 → 못 받은 까닭. 다리를 끊으면 다시 받을 길이 없다."""
    import farside
    import gather
    import mirror
    there = mirror.places(name)[0]
    if there is None:
        return "" if _sessions(conn, name)["never"] else f"{name} 의 저장소 폴더를 못 들어 마지막 커밋을 못 받았다"
    for key, repo in gather.rows().items():
        if repo.path not in there:
            continue
        if _spent(until):
            return LATER
        try:
            gather.pull(key, name, sec=PULL_SEC if until is None else min(PULL_SEC, max(5, until - time.monotonic())))
        except farside.Gone:
            pass
        except farside.Trouble as e:
            return f"{name} 에서 {key} 의 마지막 커밋을 못 받았다({e.why})"
    return ""


def _never_leased(name):
    """그 PC 에 작업 허가를 준 적이 없나 — 다리의 상태 파일이 그렇게 말할 때만이다."""
    import pclink
    row = next((r for r in pclink.links() if r["name"] == name), None)
    try:
        return row is None or not row.get("unread") and not row.get("lent") and pclink.permit_age(row) is None      # `lent` — 걷으려다 져 파일이 남아 있을 수 있다
    except pclink.PermitUnread:
        return False


def _cut(conn, name, away=False):
    """받는 일을 낮춘다 — 여기부터 못 물린다. 묻고 나서 DB 를 기다리는 사이에 뜬 세션과 옮겨 온 집을 DB 를 쥔 채 다시 본다 → 멈춘 `(걸음, 까닭)`. `away` 는 안 닿는 줄
    알고 마지막 커밋을 안 받고 온 것이다 — 그새 닿으면 물러선다."""
    import errand
    import pcready
    import tracker
    errand._mark_used()             # 이 표시가 있어야 `logins_left` 가 묻는다
    with _tx(conn):
        row = pcs.get(conn, name)
        got = read(row)
        if got is None or got["cut"]:
            return "", ""
        seen = _sessions(conn, name)
        if away and not seen["lost"]:
            return "homes", f"{_josa(name, '이', '가')} 다시 닿는다 — 다음 점검이 마지막 커밋을 받고 보통 걸음으로 뺀다"
        away = got["force"] and bool(seen["lost"])
        step, why = ("homes", _force_stuck(conn, name)) if away else _busy(conn, name)
        if why:
            return step, why
        _put(conn, row, {**got, "force": away, "cut": int(time.time()), "bare": seen["never"] and _never_leased(name), "step": "login", "why": "", "said": 0, "login": None})
        conn.execute("UPDATE pc SET jobs='run', session_slots=0, updated=? WHERE name=?", (tracker._now(), name))
        if seen["never"] or not (seen["lost"] or seen["live"] or seen["sent"]):
            conn.execute(tracker._SETTING_PUT, (tracker.PC_LEFT + name, tracker._now(), tracker._now()))
        if pcready.logged_in(name) or not seen["never"] and pcready.state(name)["at"] is None:       # 거두면 `_login` 이 지운다
            _leave_login(conn, row)
    return "", ""


def _login_due(got):
    """로그인을 아직 안 물었나 — 「그래도 뺀다」면 그 PC 에 안 묻는다."""
    return bool(got["cut"]) and got["login"] is None and not got["force"]


def _take_back(name):
    """로그인과 다리를 거두고 행을 정한다. 못 물리게 된 뒤에만 부른다."""
    import pclink
    import pcready
    import tracker

    def now():
        with contextlib.closing(tracker.connect()) as conn:
            return pcs.get(conn, name)
    if not (got := read(row := now())) or not got["cut"]:
        return
    if _login_due(got):
        _login(name)
        if not (got := read(row := now())):
            return
    left = pclink.drop(name, row["ssh"], by_hand=got["hand"] or got["force"])       # 「그래도 뺀다」면 처음부터 그 PC 에 안 잇는다 — 다리만 죽고 ssh 는 되는 때가 있다
    if owner.PERMIT in left and got["bare"]:            # 허가를 준 적이 없다
        left = pclink.drop(name, row["ssh"], by_hand=True)
    pcready.forget(name)
    with contextlib.closing(tracker.connect()) as conn:
        if left:
            _say(conn, name, "link", left)
            return
        _hand_over(conn, name, got)
        with _tx(conn):
            got = read(row := pcs.get(conn, name))
            why = got and got["del"] and pcs.running_why(conn, name, time.time())
            if got and not why:
                _put(conn, row, None)
                if got["force"] and not (got["hand"] or got["bare"]):
                    _leave_login(conn, row, permit=True)
                if got["del"]:
                    conn.execute("DELETE FROM pc WHERE name=?", (name,))
        if why:
            _say(conn, name, "row", why)


def _say(conn, name, step, why):
    with _tx(conn):
        row = pcs.get(conn, name)
        if got := read(row):
            _put(conn, row, {**got, "step": step, "why": why, "said": int(time.time())})
    print(f"[빼기] {name}: {why}", flush=True)


# ── 부르는 자리 ─────────────────────────────────────────────────────────────

@contextlib.contextmanager
def _turn(wait):
    """→ 이 프로세스의 차례인가."""
    os.makedirs(wdhome.own_in_test(wdhome.path("run")), exist_ok=True)
    fd, until = os.open(wdhome.own_in_test(wdhome.path("run", LOCK)), os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600), time.monotonic() + (WAIT_SEC if wait else 0)
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                mine = True
                break
            except BlockingIOError:
                mine = False
                if time.monotonic() >= until:
                    break
                time.sleep(0.5)
        yield mine
    finally:
        os.close(fd)


def go(wait=False, sec=None):
    """빼는 중인 PC 를 모두 민다. 다른 프로세스가 미는 중이면 `wait` 일 때만 기다린다. `sec` 를 주면 PC 가 몇이든 그 초가 지난 뒤에는 새 걸음을 시작하지 않는다."""
    import tracker
    with _turn(wait) as mine:
        if not mine:
            return
        with contextlib.closing(tracker.connect()) as conn:
            rows = [r for r in pcs.rows(conn) if r["leaving"]]
        names = [r["name"] for r in sorted(rows, key=lambda r: read(r)["said"])]       # 지난번에 차례가 안 온 PC 부터 — 앞의 하나가 늘 `sec` 를 다 쓸 수 있다
        until = None if sec is None else time.monotonic() + sec
        for name in names:
            if _spent(until):
                return
            try:
                push(name, until)
            except Exception as e:  # noqa: BLE001 — 뒤의 PC 까지 세우지 않는다. 다음 회차가 이 걸음부터 다시 한다
                traceback.print_exc()
                with contextlib.suppress(sqlite3.Error), contextlib.closing(tracker.connect()) as conn:
                    _say(conn, name, (read(pcs.get(conn, name)) or {}).get("step") or "sessions", f"정리하다 졌다({type(e).__name__}: {e}) — 5분 뒤 다시 한다")


def tend():
    """5분 점검이 부른다. 빼는 중인 PC 가 없으면 DB 를 안 연다: 콘솔이 30초마다 적는 `pcs.json` 이 말한다."""
    seen = (pcs.read_state() or {}).get("pcs")
    if any(isinstance(r, dict) and r.get("leaving") for r in (seen if isinstance(seen, list) else ())):
        go(sec=TEND_SEC)


_kicking, _kicked = threading.Lock(), threading.Event()


def kick():
    """단추를 누른 뒤에 부른다. 새 프로세스가 곧바로 민다 — 화면은 안 기다린다. 못 띄우거나 도중에 죽으면 5분 점검이 잇는다."""
    if wdhome.in_pytest() and wdhome.is_default():
        return
    _kicked.set()
    threading.Thread(target=_kick, daemon=True).start()


def _kick():
    while _kicked.is_set() and _kicking.acquire(blocking=False):
        try:
            _kicked.clear()
            subprocess.run([sys.executable, os.path.abspath(__file__), "go"], stdin=subprocess.DEVNULL, start_new_session=True)
        except OSError as e:
            print(f"[빼기] 못 띄웠다: {e}", file=sys.stderr, flush=True)
        finally:
            _kicking.release()


# ── 화면이 읽는 것 ──────────────────────────────────────────────────────────

STEPS = (("block", "새 발사 막기"), ("sessions", "도는 세션"), ("homes", "저장소의 집 옮기기"), ("login", "보낸 로그인 거두기"), ("link", "다리 끊기"))


def _moved(conn, name, got):
    """시작할 때 거기 있던 집 가운데 떠난 것 `[(저장소, 간 곳)]`."""
    import gather
    out = []
    for key in got["homes"]:
        row = conn.execute("SELECT home FROM repo WHERE key=?", (key,)).fetchone()
        if row and (row[0] or "") != name:
            out.append((key, row[0] or (hub if (hub := gather.hub_name()) != gather.HUB else "관제소 PC")))
    return out


def _homes_said(moved):
    from repo_state import josa
    return "; ".join(f"{key} 의 집은 이미 {josa(to, '으로', '로')} 갔고 돌아오지 않는다" for key, to in moved) + " — 저장소 화면에서 다시 고른다"


def _by_hand(name, ssh):
    """그 PC 에 남는 것마다 사람이 칠 명령. `cmd` 는 그 PC 에서, `ssh` 는 관제소 PC 에서 칠 것이다."""
    import claude_run
    import pclink
    login, permit = "claude auth logout", f"rm -f {shlex.quote(pclink.run_path(owner.PERMIT))}"

    def one(key, text, note, cmd):
        return {"key": key, "text": text, "note": note, "on": name, "cmd": cmd, "ssh": f"ssh -t {shlex.quote(ssh)} {shlex.quote('bash -lc ' + shlex.quote(cmd))}"}
    return {"login": one("login", f"Claude 로그인이 {name} 에 남는다", f"{name} 에서 따로 쓰는 로그인이면 안 친다", login),
            "stop": one("stop", f"먼저 {name} 의 배경 세션을 모두 끈다", "대화는 남는다. 사람 터미널은 안 건드린다", claude_run.stop_all_line()),
            "permit": one("permit", f"작업 허가 파일이 {name} 에 남는다", f"옛 세션을 멈춰 두는 파일이라 그대로 두어도 된다. {name} 에서 배경 세션을 따로 쓰려면 지우되, "
                          "반드시 먼저 앞의 명령으로 세션을 끈다 — 켜진 채 지우면 옛 세션이 다시 일한다", permit),
            "owner": one("owner", f"{_josa(name, '이', '가')} 이 관제소의 작업자로 적힌 채 남는다", f"그대로 두어도 된다. 다시 더하면 이어서 쓴다. {_josa(name, '을', '를')} 혼자 쓰거나 다른 관제소에 더하려면, "
                         "정리가 끝나고 그 PC 의 배경 세션을 끈 뒤 지운다", f"rm -f {wdhome.DEFAULT}/{owner.NAME}")}


def view(conn, row):
    """빼는 중인 등록 행이 화면에 보일 것, 빼는 중이 아니면 None(SQL 0). 다리를 끊은 행(`jobs` 가 `run`)도 다 걷기 전이면 여기다.

    `{"name", "at", "del", "how", "steps": [{"key", "name", "state", "text", "left"}], "n": 지금 걸음(1부터), "lost": 안 닿는 까닭, "live": [{"bg", "sid", "issue", "title",
    "since"}], "terms": 사람 터미널의 수, "homes": [(저장소, 간 곳 — 아직이면 빈 글)], "why": 멈춘 까닭, "said": 그 까닭을 적은 때, "end": 끝나면 어떻게 되나,
    "home_note": 취소해도 안 돌아오는 집, "can": {"cancel", "force", "move", "permit_gone": 「그 PC 에서 지웠다」}, "no_force": 「그래도 뺀다」가 안 되는 까닭, "link_failed": 다리를 마지막으로 맞추다 진 `{"at", "why"}` 나
    None}`. `state` 는 `ok`·`now`·`wait`·`bad`·`hand`(사람이 친다)이고
    `left` 는 사람이 칠 것(`_by_hand` 의 값)이다."""
    if (got := read(row)) is None:
        return None
    import pclink
    name, cut = row["name"], bool(got["cut"])
    seen = {"lost": "", "live": [], "terms": 0, "sent": 0, "never": False} if cut else _sessions(conn, name)
    lost = "" if seen["never"] else seen["lost"]
    moved, stay = _moved(conn, name, got), _homes(conn, name)
    step, _why = ("login" if _login_due(got) else "link", "") if cut else _busy(conn, name)
    last = not step                     # 남은 것은 마지막 커밋을 받는 일이다
    step = step or "homes"
    at = [k for k, _n in STEPS].index(step)
    hand, stuck = _by_hand(name, row["ssh"]), bool(cut and got["why"])
    homes = [*moved, *((k, "") for k in stay)]
    said = got["why"] if got["step"] in (step, "row") else ""
    texts = {"block": "", "sessions": "모두 끝났다" if at > 1 else _why or "", "homes": " · ".join(f"{k} → {to}" if to else k for k, to in homes) or ("마지막 커밋을 받는다" if last else "집이 아니다"),
             "login": "거두는 중이다" if step == "login" else "사람이 친다" if cut or got["force"] else "다시 닿으면 관제소가 거둔다" if lost else "세션이 끝난 뒤 관제소가 거둔다", "link": "작업 허가와 거울도 지운다"}
    steps = []
    for i, (key, label) in enumerate(STEPS):
        state = "ok" if i < at else "now" if i == at else "wait"
        text, left = texts[key], []
        if key == "login" and (i < at or lost):         # 도는 세션이 있을 때 치면 그 세션이 로그인을 잃는다. 안 닿으면 남는 것을 다 말한다
            took = got["login"]
            state, left = ("ok", []) if took and took["left"] is False else ("hand", [hand["login"]])
            text = took and took["said"] or text
        elif i == at and key != "sessions" and said:
            text = said
        if i == at and (lost or stuck and got["step"] == "link"):
            state = "bad"
        if key == "link" and (lost or stuck and owner.PERMIT in got["why"]):
            left = [hand["stop"], hand["permit"], hand["owner"]]
        steps.append({"key": key, "name": label, "state": state, "text": text, "left": left})
    no_force = "" if cut else _force_stuck(conn, name)
    return {"name": name, "at": got["at"], "del": got["del"], "how": got["how"], "steps": steps, "n": at + 1, "lost": lost, "live": _named(conn, seen["live"]), "terms": seen["terms"],
            "homes": homes, "why": said or _why, "said": got["said"] if said else 0,
            "end": f"{_josa(name, '이', '가')} 등록에서 지워진다" if got["del"] else f"{_josa(name, '은', '는')} 무거운 실행만 받는다", "home_note": _homes_said(moved) if moved and not cut else "",
            "can": {"cancel": not cut, "force": not got["force"] and bool(lost or stuck) and not no_force, "move": not cut and bool(seen["live"]) and can_move(),
                    "permit_gone": stuck and owner.PERMIT in got["why"] and not got["hand"]}, "no_force": no_force,
            "link_failed": pclink._last_failed()}


def _named(conn, rows):
    """산 목록의 행들 → 화면이 부르는 이름. 조각이나 일반 대화의 세션이면 이슈 없이 세션의 이름만 든다."""
    out = []
    for r in rows:
        bg = r.get("bg") or (r.get("sid") or "")[:8]
        got = conn.execute("SELECT i.id, i.title FROM issue_session s JOIN issue_task i ON i.id=s.issue_id WHERE s.bg_id=? AND s.origin<>'commit' ORDER BY s.id DESC LIMIT 1", (bg,)).fetchone()
        out.append({"bg": bg, "sid": r.get("sid") or "", "issue": got and got[0], "title": got[1] if got else r.get("name") or "", "since": (r.get("started_at") or 0) / 1000})
    return out


def line(conn, row):
    """`bin/pc list` 의 한 줄, 빼는 중이 아니면 빈 글."""
    got = view(conn, row)
    return f"세션 정리 중 {got['n']}/{len(STEPS)}" + (f" — {got['why']}" if got["why"] else "") if got else ""


def logins_left(conn):
    """뺐는데 로그인을 안 거둔 PC 들 `[{"pc", "at", "ssh": 등록할 때의 ssh 자리, "hand": 칠 명령(`_by_hand` 의 값), "more": 차례대로 칠 나머지 — 작업자로
    적힌 것, 「그래도 뺀다」로 허가도 남았으면 그 앞에 둘}]`. 다른 PC 를 쓴 적이 없으면 SQL 이 없다."""
    import errand
    if not errand.used():
        return []
    out = []
    for key, value in conn.execute("SELECT key, value FROM setting WHERE key>=? AND key<? ORDER BY key", (LOGIN, LOGIN[:-1] + "/")):
        with contextlib.suppress(ValueError, LookupError, TypeError):
            got, name = json.loads(value), key[len(LOGIN):]
            if (going := read(pcs.get(conn, name))) and _login_due(going):
                continue                # 관제소가 이제 거둔다
            hand = _by_hand(name, got["ssh"])
            out.append({"pc": name, "at": got["at"], "ssh": got["ssh"], "hand": hand["login"], "more": [*([hand["stop"], hand["permit"]] if got.get("permit") else []), hand["owner"]]})
    return out


if __name__ == "__main__":
    if sys.argv[1:] != ["go"]:
        sys.exit("go")
    owner.require("빼기")
    go(wait=True)
