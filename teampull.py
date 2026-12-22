"""받기(이슈 #2294 판 C 3.7) — `GET /changes` 페이지를 넣고 커서를 올리고, 세대가 바뀌면 처음부터 다시 받고, 리포트·첨부
본문을 내려받는다.

- **한 페이지 = 한 트랜잭션.** 페이지의 변경을 모두 넣는 일과 `team.cursor` 를 `next` 로 올리는 일이 함께 커밋되므로
  도중에 꺼져도 건너뛰는 변경이 없다. 커서는 `MAX` 로만 올라간다 — 합류 CLI 와 스레드가 같은 페이지를 함께 받아도
  안전하다(넣기는 몇 번 해도 같다). 넣은 뒤 할 일(재개·알림)은 커밋 뒤 `teamapply.run_after` 가 한다.
- **첫 따라잡기는 조용히.** `team.caught_up` 이 서기 전(합류 뒤 옛 이력을 처음 받는 동안)에는 넣은 뒤 할 일에서
  `fetch` 만 남긴다 — 옛 결정 알림이 한꺼번에 나가거나 옛 답으로 세션이 다시 뜨지 않게. 표지는 `pull_once` 가 `more`
  거짓까지 다 받은 때 처음 선다(중간에 끊겨 커서가 올랐어도 아직 따라잡기 중이다).
- **세대가 바뀌면**(410 `epoch_changed`·409 `cursor_ahead`, 갈래는 `teamsync.on_http_fail`) `team.resync='1'` 이 서고
  보내기가 쉰다. `resync` 가 커서 0 부터 모두 덮어 받고, 서버에 없는 팀 번호대 행을 `team.orphans` 에 적고(지우지
  않는다 — 다시 올릴지는 사람이 정한다) 표시를 지운다. 도중에 끊기면 표시가 남아 다음 바퀴가 0 부터 다시 한다.
- **본문**은 `team_fetch` 줄이다. `fetch_due` 는 `wait` 줄(열렸거나 30일 안에 바뀐 이슈의 리포트)을 미리 받고,
  `fetch_now` 는 화면이 본문을 열 때 받는다(첨부·그 밖의 리포트는 `lazy` 라 이때 처음 받는다). 받은 바이트는 줄의
  sha 와 응답 머리 `X-Report-Sha256`·`X-File-Sha256` 에 대조하고, 다르면 쓰지 않고 줄을 `bad` 로 둔다. 리포트에
  묶음(`bundle_files>0`)이 있으면 본문 뒤에 `GET /reports/<rid>/bundle` 의 tar 도 받아 서버 올리기와 같은 검사로
  `bundle_dir` 에 푼다(판 5 결함 2) — 묶음이 실패해도 본문은 남고, 다음 바퀴가 묶음만 다시 받는다.
- **넣기가 실패하면**(이월 결함 2) 그 페이지는 되돌리고 끊김 표시(`mark_down`)를 세운다 — 다시 시도는 끊김 미루기
  (5…300초)를 따르고 `/team` 이 10분 뒤 경고 색이 된다. 알림은 같은 커서에서 한 건(30일 dedup).

서버에는 `GET` 만 낸다(쓰기 요청을 내는 모듈은 `teampush`·`teamsync`·`teampromote` 뿐이다)."""
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import traceback

import issue_file
import issue_report
import teamapply
import teamrange
import teamschema
import teamsync
import tracker

PAGE = 200                                   # 한 페이지의 변경 수(`limit`)
_BLOB = {"report": ("/reports", "x-report-sha256", issue_report.path_for),
         "file": ("/files", "x-file-sha256", issue_file.path_for)}
_SOURCE_TABLE = {"report": "issue_report", "file": "issue_file"}


def _warn(what, exc=""):
    print(f"[teampull] {what} {exc}".rstrip(), file=sys.stderr)


def _set_raw(conn, key, value):
    """설정 하나 — 커밋하지 않는다(받기 트랜잭션 안에서 쓴다)."""
    now = tracker._now()
    conn.execute("INSERT INTO setting(key, value, updated) VALUES(?, ?, ?)"
                 " ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated=excluded.updated",
                 (key, str(value), now))


def _caught_up(conn):
    return teamsync.setting(conn, "team.caught_up") == "1"


# ── 페이지 ────────────────────────────────────────────────────────────

def _page(conn, after, seen=None, *, held=None, quiet=False, now=None):
    """`after` 다음 한 페이지를 받아 넣는다 → 응답 사전, 실패면 None(까닭은 `on_http_fail` 이 설정에 적었다).
    `quiet` 면 넣은 뒤 할 일에서 `fetch` 만 남긴다(첫 따라잡기). `seen`·`held` 는 다시 받기(`resync`)가 모으는 것이다(`teamapply.Ctx`)."""
    code, body, _h = teamsync.api(conn, "GET", "/changes", query={"after": after, "limit": PAGE},
                                  timeout=teamsync.JSON_TIMEOUT)
    if code != 200:
        teamsync.on_http_fail(conn, code, body, _h, now=now)      # 갈래는 작업 4 의 한 자리
        return None
    if not isinstance(body, dict) or not isinstance(body.get("changes"), list):
        _warn("받기 응답 꼴이 틀렸다", repr(body)[:200])
        return None
    ctx = teamapply.Ctx(ranges=teamrange.ranges_of(conn), me=teamsync.login(conn), after=[], seen=seen, held=held)
    try:
        with teamschema.applying(conn, f"pull:{after}"):          # BEGIN IMMEDIATE … COMMIT
            teamsync.refuse_if_left(conn)                         # 떠난 뒤 온 페이지는 지운 행을 되살린다(판 5 결함 3)
            for c in body["changes"]:
                teamapply.apply(conn, c, ctx)
            now_s = tracker._now()
            conn.execute("INSERT INTO setting(key, value, updated) VALUES('team.cursor', ?, ?)"
                         " ON CONFLICT(key) DO UPDATE SET"
                         " value=CAST(MAX(CAST(value AS INTEGER), CAST(excluded.value AS INTEGER)) AS TEXT),"
                         " updated=excluded.updated", (str(int(body["next"])), now_s))
            _set_raw(conn, "team.head", body.get("head", body["next"]))
            conn.execute("DELETE FROM setting WHERE key='team.pull_fail'")   # 넣었다 — 다음 실패는 다시 알린다
    except teamsync.Left:
        _warn(f"팀을 떠났다 — 받은 페이지를 넣지 않는다(after={after})")
        return None
    except Exception as exc:                                      # noqa: BLE001 — 넣기 실패는 끊김으로 접는다
        # `applying` 이 되돌린 뒤라 트랜잭션 밖이다 — 커서는 그대로고 `mark_down` 의 커밋이 안전하다. 끊김 표시가
        # 없으면 스레드가 2초마다 같은 페이지를 다시 받고 `/team` 은 끝내 경고 색이 되지 않는다.
        _warn(f"받기 넣기 실패(after={after})", repr(exc))
        print(traceback.format_exc(), file=sys.stderr)
        teamsync.mark_down(conn, now=now)
        if not _is_lock(exc):                                     # 잠깐의 잠금은 미루기로 풀린다 — 알리지 않는다
            _notify_apply_fail(conn, after, exc)
        return None
    if quiet:
        ctx.after = [a for a in ctx.after if a[0] == "fetch"]
    teamapply.run_after(conn, ctx)                                # 커밋 뒤 — 재개·알림
    return body


def _is_lock(exc):
    """다른 연결이 쓰기 잠금을 쥐어 `BEGIN IMMEDIATE`·쓰기가 기다리다 진 것 — 서버 변경을 못 넣는 고장이 아니다."""
    return isinstance(exc, sqlite3.OperationalError) and any(w in str(exc).lower() for w in ("locked", "busy"))


def _notify_apply_fail(conn, after, exc):
    """넣기 실패 알림 — 같은 커서에서 한 번. 끊김 미루기마다 다시 실패하므로 `team.pull_fail` 에 커서를 적어 두고 같은
    커서면 알림을 부르지 않는다(부르면 dedup 에 막힌 원장 행이 다시 시도마다 쌓인다). dedup 키도 커서다(30일)."""
    if teamsync.setting(conn, "team.pull_fail") == str(after):
        return
    teamsync.set_setting(conn, "team.pull_fail", after)
    try:
        import config
        import notify
        notify.emit_detail("team", "팀 받기가 멈췄다 — 서버 변경을 넣지 못한다",
                           body=f"커서 {after} 다음 페이지를 넣다 실패했다: {type(exc).__name__}: {exc}"[:500],
                           url=f"{config.OPS_SVC_BASE}/team", dedup=f"team_pull_apply:{after}",
                           about="팀 받기", gist="서버 변경을 넣지 못해 받기가 멈췄다")
    except Exception as e:  # noqa: BLE001 — 알림 실패가 받기를 멈추지 않는다
        _warn("알림 실패", repr(e))


def _pages(conn, after, seen=None, *, held=None, quiet=False, now=None):
    """`more` 가 거짓일 때까지 → (넣은 변경 수, 끝까지 받았나, 받은 데까지의 순번)."""
    n = 0
    while True:
        body = _page(conn, after, seen, held=held, quiet=quiet, now=now)
        if body is None:
            return n, False, after
        n += len(body["changes"])
        nxt = int(body["next"])
        if not body.get("more"):
            return n, True, nxt
        if nxt <= after:
            _warn(f"받기 커서가 나아가지 않는다(after={after}, next={nxt}) — 이번 받기를 멈춘다")
            return n, False, after
        after = nxt


def pull_once(conn, *, now=None):
    """`team.cursor` 다음부터 `more` 가 거짓일 때까지 받는다 → 넣은 변경 수. 다 받았으면 `team.last_pull` 을 적고
    끊김 표시를 지우고, 첫 따라잡기였으면 `team.caught_up='1'` 을 세운다."""
    quiet = not _caught_up(conn)
    n, done, _at = _pages(conn, int(teamsync.setting(conn, "team.cursor") or 0), quiet=quiet, now=now)
    if done:
        teamsync.set_setting(conn, "team.last_pull", teamsync.now_str(now))
        if quiet:
            teamsync.set_setting(conn, "team.caught_up", "1")
        teamsync.mark_up(conn)
    return n


# ── 옛 로그의 쓴 사람 ─────────────────────────────────────────────────

LOG_BY_KEY = "team.log_by"                   # 여기까지 읽었다(일지 순번), 다 읽었으면 "done"


def fill_log_by(conn, *, now=None):
    """쓴 사람 칸(`issue_log.by_login`)이 생기기 전에 받은 줄을 한 번 채운다(이슈 #20519) → 이번에 읽은 쪽 수. 이미 지나간 일지를
    처음부터 커서까지 다시 읽어 로그 줄의 `by` 만 적는다 — 다른 변경은 넣지 않아 알림·재개·이슈 칸이 움직이지 않는다. 쪽마다
    `team.log_by` 에 자리를 적어 끊기면 거기서 잇는다. 빈 칸이 없는 콘솔은 망을 부르지 않고 끝낸다. 첫 따라잡기 전에는 아무것도
    안 한다(그 길로 받는 줄은 처음부터 칸이 찬다)."""
    at = teamsync.setting(conn, LOG_BY_KEY)
    if at == "done" or not _caught_up(conn):
        return 0
    first, last = (teamrange.ranges_of(conn) or {}).get("issue_log", (0, -1))
    if conn.execute("SELECT 1 FROM issue_log WHERE id BETWEEN ? AND ? AND by_login='' LIMIT 1", (first, last)).fetchone() is None:
        teamsync.set_setting(conn, LOG_BY_KEY, "done")
        return 0
    after, end, n = int(at or 0), int(teamsync.setting(conn, "team.cursor") or 0), 0
    while after < end:
        code, body, h = teamsync.api(conn, "GET", "/changes", query={"after": after, "limit": PAGE},
                                     timeout=teamsync.JSON_TIMEOUT)
        if code != 200:
            teamsync.on_http_fail(conn, code, body, h, now=now)
            return n
        if not isinstance(body, dict) or not isinstance(body.get("changes"), list) or int(body["next"]) <= after:
            _warn("옛 로그의 쓴 사람을 채우다 멈췄다 — 응답 꼴이 틀렸거나 나아가지 않는다", repr(body)[:200])
            return n
        after, n = int(body["next"]), n + 1
        try:
            with teamschema.applying(conn, "log_by"):
                teamsync.refuse_if_left(conn)
                for c in body["changes"]:
                    if c.get("entity") == "log" and isinstance(c.get("data"), dict):
                        teamapply.fill_log_by(conn, c["data"])
                _set_raw(conn, LOG_BY_KEY, after)
        except teamsync.Left:
            return n
        except sqlite3.OperationalError as exc:
            if not _is_lock(exc):
                raise
            return n                                     # 잠깐의 잠금 — 적어 둔 자리에서 다음 바퀴가 잇는다
    teamsync.set_setting(conn, LOG_BY_KEY, "done")
    return n


# ── 세대가 바뀌면 ─────────────────────────────────────────────────────

def _orphans(conn, seen):
    """팀 번호대 로컬 행 가운데 이번에 받지 못한 것 → `{"issue": [번호…], "<표>": 개수, …}`(없는 표는 뺀다)."""
    out = {}
    for table, (first, ceiling) in (teamrange.ranges_of(conn) or {}).items():
        ids = [r[0] for r in conn.execute(f"SELECT id FROM {table} WHERE id BETWEEN ? AND ? ORDER BY id",
                                          (first, ceiling)) if (table, r[0]) not in seen]
        if ids:
            out[table] = ids if table == "issue" else len(ids)
    return out


def _drop_unseen_tjobs(conn, seen):
    """다시 받기에서 오지 않은 팀 작업 사본(`team_tjob`)을 걷는다 — 서버 작업 id 는 팀 번호대가 아니라 `_orphans` 가 세지 않고,
    남기면 새 세대 서버에 없는 작업이 `/batch` 에 선다. 사본일 뿐이라(일정과 장부는 서버가 든다) 남겨 둘 까닭이 없다.
    표가 없으면(옛 합류) 아무것도 안 한다."""
    keep = {rid for table, rid in seen if table == "team_tjob"}
    try:
        ids = [r[0] for r in conn.execute("SELECT id FROM team_tjob")]
    except sqlite3.OperationalError:
        return
    gone = [(i,) for i in ids if i not in keep]
    if gone:
        conn.executemany("DELETE FROM team_tjob WHERE id=?", gone)
        conn.commit()


def _drop_unseen_asks(conn, seen):
    """다시 받기에서 오지 않은 팀원 요청 사본(`team_ask`)을 걷는다 — 새 세대 서버에 없는 요청이 요청으로 남지 않게(`_drop_unseen_tjobs` 와
    같은 까닭). 이 콘솔 장부(`ask_wait`·`ask_notice`)는 서버가 모르는 몫이라 둔다. 표가 없으면(옛 합류) 아무것도 안 한다."""
    keep = {rid for table, rid in seen if table == "team_ask"}
    try:
        ids = [r[0] for r in conn.execute("SELECT issue_id FROM team_ask")]
    except sqlite3.OperationalError:
        return
    gone = [(i,) for i in ids if i not in keep]
    if gone:
        conn.executemany("DELETE FROM team_ask WHERE issue_id=?", gone)
        conn.commit()


def resync(conn, *, now=None):
    """커서 0 부터 모두 덮어 받는다(보내기는 `team.resync='1'` 동안 쉰다) → 서버에 없는 팀 기록(`team.orphans` 에도
    적는다). 받지 못한 팀 작업 사본은 걷는다(`_drop_unseen_tjobs`). 팀 기본값·잠금은 받는 동안 고치지 않고 모아 두었다가 끝에서 한 번에 바꾼다
    (`teamset.swap`, 이슈 #20575) — 쪽 사이나 끊긴 자리에서 이미 풀린 옛 잠금이 듣지 않게. 도중에 끊기면 None — 표시가 남아 다음 바퀴가 다시 한다. 따라잡은 사본이면 새 것을 알리고, 아직 첫
    따라잡기 중이면 그때처럼 조용히 넣는다(`team.caught_up` 은 건드리지 않는다)."""
    import teamset  # 함수 안 — 맨 위는 뿌리 모듈만
    teamsync.set_setting(conn, "team.cursor", "0")
    teamsync._clear(conn, teamset.HEAD_KEY)                  # 사본의 순번은 앞 세대 것이다 — 그 사이의 10분 채우기가 견주지 않고 갈아 끼운다
    seen, held = set(), {}
    _n, done, last = _pages(conn, 0, seen, held=held, quiet=not _caught_up(conn), now=now)
    if not done:
        return None
    orphans = _orphans(conn, seen)
    _drop_unseen_tjobs(conn, seen)
    _drop_unseen_asks(conn, seen)
    teamset.swap(conn, held, last)                           # 팀 기본값·잠금 사본(이슈 #20575) — 오지 않은 칸도 걷는다
    teamsync.set_setting(conn, "team.orphans", json.dumps(orphans, ensure_ascii=False))
    teamsync.set_setting(conn, "team.last_pull", teamsync.now_str(now))
    teamsync._clear(conn, "team.resync")
    teamsync.mark_up(conn)
    return orphans


# ── 본문 ──────────────────────────────────────────────────────────────

def _sha_of_file(path):
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


def _write(path, data):
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=os.path.basename(path) + ".", suffix=".tmp", dir=os.path.dirname(path))      # 600. 같은 본문을 함께 받는 둘이 서로의 임시 파일을 안 건드린다
    try:
        with open(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)                 # 원자 교체 — 반쯤 쓰인 본문을 열지 않게
    except BaseException:
        os.unlink(tmp)
        raise


def _set_state(conn, kind, fid, state, *, bump=False):
    with conn:
        conn.execute(f"UPDATE team_fetch SET state=?{', tries=tries+1' if bump else ''} WHERE kind=? AND id=?",
                     (state, kind, fid))


def _wants_bundle(conn, kind, fid, iid):
    """그 리포트에 묶음이 있는데(`bundle_files>0`) 디스크에 아직 없나(판 5 결함 2). 묶음은 임시 폴더에 다 쓴 뒤 이름을
    바꿔 서므로(`issue_report._write_bundle`) 폴더가 있으면 다 받은 것이다."""
    if kind != "report":
        return False
    r = conn.execute("SELECT bundle_files FROM issue_report WHERE id=?", (int(fid),)).fetchone()
    return bool(r is not None and (r["bundle_files"] or 0) > 0
                and not os.path.isdir(issue_report.bundle_dir(iid, fid)))


def _bundle_warn(iid, fid, why):
    """묶음을 못 받았다 — stderr 와 `team` 알림 한 건(리포트마다 한 번, dedup). 알림 실패는 삼킨다."""
    _warn(f"report {fid} 묶음 받기 실패", why)
    try:
        import config
        import notify
        notify.emit_detail("team", f"리포트 {fid} 의 시안 묶음을 받지 못했다 — 본문만 있다",
                           body=f"#{iid} 리포트 {fid}: {why}"[:500], url=f"{config.OPS_SVC_BASE}/issues/{iid}",
                           issue_id=iid, dedup=f"team_bundle:{int(fid)}",
                           about="", gist=f"리포트 {fid} 의 시안 묶음을 받지 못했다 — 본문만 있다")
    except Exception as e:  # noqa: BLE001 — 알림 실패가 받기를 멈추지 않는다
        _warn("알림 실패", repr(e))


def _fetch_bundle(conn, fid, iid, *, now=None):
    """리포트 묶음 하나 — `GET /reports/<rid>/bundle` 의 tar 를 서버 올리기와 같은 검사(`issue_report.unpack_bundle`)로
    읽어 `bundle_dir` 에 푼다(판 5 결함 2). 결과 갈래는 본문과 같다 — 끊김·거절은 `"stop"`(줄은 `wait` 그대로), 받을 수
    없는 응답·검사 거절은 `"bad"`, 디스크 쓰기 실패는 줄을 `wait` 로 두고 `"stop"`(다음 바퀴가 다시 받는다). 서버에
    묶음이 없으면(204) 받을 것이 없어 `"done"` 이다. 본문은 이미 디스크에 있다 — 여기서 실패해도 지우지 않는다."""
    code, body, headers = teamsync.api(conn, "GET", f"/reports/{int(fid)}/bundle", timeout=teamsync.BLOB_TIMEOUT)
    if code == 204:
        _warn(f"report {fid} 묶음이 서버에 없다 — 본문만 둔다")
        return "done"
    if code != 200:
        if teamsync.on_http_fail(conn, code, body, headers, now=now) != "http":
            return "stop"
        _bundle_warn(iid, fid, f"응답 {code}")
        _set_state(conn, "report", fid, "bad", bump=True)
        return "bad"
    try:
        if not isinstance(body, bytes):
            raise ValueError("tar 가 아닌 응답")
        files = issue_report.unpack_bundle(body)
    except ValueError as e:
        _bundle_warn(iid, fid, str(e))
        _set_state(conn, "report", fid, "bad", bump=True)
        return "bad"
    try:
        issue_report._write_bundle(iid, fid, files)
    except OSError as e:
        _bundle_warn(iid, fid, f"디스크 쓰기 실패 {e!r}")
        _set_state(conn, "report", fid, "wait", bump=True)
        return "stop"
    return "done"


def _fetch_one(conn, kind, fid, iid, sha, *, now=None, timeout=teamsync.BLOB_TIMEOUT):
    """본문 하나 → `"done"`·`"bad"`(sha 가 다르다·받을 수 없는 응답)·`"stop"`(끊김·거절·다시 받기 표시가 섰다).
    디스크에 이미 같은 sha 의 본문이 있으면 받지 않는다. 리포트에 묶음이 있으면 본문 뒤에 묶음도 받는다
    (`_fetch_bundle`) — 본문은 먼저 쓰여 묶음이 실패해도 산다. 본문만 있고 묶음이 없는 줄은 다음 바퀴가 묶음만 받는다."""
    prefix, header, path_for = _BLOB[kind]
    path = path_for(iid, fid)
    if sha and _sha_of_file(path) == sha:
        return _finish(conn, kind, fid, iid, now=now)
    code, body, headers = teamsync.api(conn, "GET", f"{prefix}/{int(fid)}", timeout=timeout)
    if code != 200:
        if teamsync.on_http_fail(conn, code, body, headers, now=now) != "http":
            return "stop"
        _warn(f"{kind} {fid} 본문 받기 실패", f"{code}")
        _set_state(conn, kind, fid, "bad", bump=True)
        return "bad"
    got = hashlib.sha256(body).hexdigest() if isinstance(body, bytes) else None
    want = {s for s in (sha, (headers or {}).get(header, "")) if s}
    if got is None or any(s != got for s in want):
        _warn(f"{kind} {fid} 본문 sha 가 맞지 않는다", f"받음 {got} · 기대 {sorted(want)}")
        _set_state(conn, kind, fid, "bad", bump=True)
        return "bad"
    try:
        _write(path, body)
    except OSError as e:
        _warn(f"{kind} {fid} 본문 쓰기 실패", repr(e))
        _set_state(conn, kind, fid, "wait", bump=True)
        return "stop"
    return _finish(conn, kind, fid, iid, now=now)


def _finish(conn, kind, fid, iid, *, now=None):
    """본문이 디스크에 맞게 있다 — 받을 묶음이 남았으면 받고, 다 있으면 줄을 `done` 으로."""
    if _wants_bundle(conn, kind, fid, iid):
        out = _fetch_bundle(conn, fid, iid, now=now)
        if out != "done":
            return out
    _set_state(conn, kind, fid, "done")
    return "done"


def fetch_due(conn, *, limit=5, now=None):
    """`team_fetch` 의 `wait` 줄을 `limit` 개까지 받는다 → 받은(`done`) 수. 끊김·거절 표시가 서면 멈춘다."""
    done = 0
    for r in conn.execute("SELECT kind, id, issue_id, sha256 FROM team_fetch WHERE state='wait' ORDER BY rowid"
                          " LIMIT ?", (int(limit),)).fetchall():
        if r["kind"] not in _BLOB:
            continue
        out = _fetch_one(conn, r["kind"], r["id"], r["issue_id"], r["sha256"], now=now)
        if out == "stop":
            break
        done += out == "done"
    return done


def fetch_now(conn, kind, id, *, now=None, timeout=teamsync.BLOB_TIMEOUT):  # noqa: A002 — 계약 이름(spec 3.7)
    """화면이 본문을 열 때 — 그 본문을 지금 받는다 → 디스크에 맞는 본문이 있게 됐나. 끊김·거절 동안은 기다리지 않고
    거짓. 줄이 없으면 메타 행에서 이슈·sha 를 읽어 줄을 세운다. timeout: 서버 답을 기다리는 상한(초)."""
    if kind not in _BLOB:
        return False
    fid = int(id)
    r = conn.execute("SELECT issue_id, sha256 FROM team_fetch WHERE kind=? AND id=?", (kind, fid)).fetchone()
    if r is None:
        meta = conn.execute(f"SELECT issue_id, sha256 FROM {_SOURCE_TABLE[kind]} WHERE id=?", (fid,)).fetchone()
        if meta is None:
            return False
        with conn:
            conn.execute("INSERT OR IGNORE INTO team_fetch(kind, id, issue_id, sha256, state)"
                         " VALUES(?, ?, ?, ?, 'lazy')", (kind, fid, meta["issue_id"], meta["sha256"] or ""))
        r = meta
    sha = r["sha256"] or ""
    if sha and _sha_of_file(_BLOB[kind][2](r["issue_id"], fid)) == sha \
            and not _wants_bundle(conn, kind, fid, r["issue_id"]):
        _set_state(conn, kind, fid, "done")
        return True
    if not teamsync.can_talk(conn, now):
        return False
    return _fetch_one(conn, kind, fid, r["issue_id"], sha, now=now, timeout=timeout) == "done"
