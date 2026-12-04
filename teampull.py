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
  sha 와 응답 머리 `X-Report-Sha256`·`X-File-Sha256` 에 대조하고, 다르면 쓰지 않고 줄을 `bad` 로 둔다.

서버에는 `GET` 만 낸다(쓰기 요청을 내는 모듈은 `teampush`·`teamsync`·`teampromote` 뿐이다)."""
import hashlib
import json
import os
import sys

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

def _page(conn, after, seen=None, *, quiet=False, now=None):
    """`after` 다음 한 페이지를 받아 넣는다 → 응답 사전, 실패면 None(까닭은 `on_http_fail` 이 설정에 적었다).
    `quiet` 면 넣은 뒤 할 일에서 `fetch` 만 남긴다(첫 따라잡기)."""
    code, body, _h = teamsync.api(conn, "GET", "/changes", query={"after": after, "limit": PAGE},
                                  timeout=teamsync.JSON_TIMEOUT)
    if code != 200:
        teamsync.on_http_fail(conn, code, body, _h, now=now)      # 갈래는 작업 4 의 한 자리
        return None
    if not isinstance(body, dict) or not isinstance(body.get("changes"), list):
        _warn("받기 응답 꼴이 틀렸다", repr(body)[:200])
        return None
    ctx = teamapply.Ctx(ranges=teamrange.ranges_of(conn), me=teamsync.login(conn), after=[], seen=seen)
    with teamschema.applying(conn, f"pull:{after}"):              # BEGIN IMMEDIATE … COMMIT
        for c in body["changes"]:
            teamapply.apply(conn, c, ctx)
        now_s = tracker._now()
        conn.execute("INSERT INTO setting(key, value, updated) VALUES('team.cursor', ?, ?)"
                     " ON CONFLICT(key) DO UPDATE SET"
                     " value=CAST(MAX(CAST(value AS INTEGER), CAST(excluded.value AS INTEGER)) AS TEXT),"
                     " updated=excluded.updated", (str(int(body["next"])), now_s))
        _set_raw(conn, "team.head", body.get("head", body["next"]))
    if quiet:
        ctx.after = [a for a in ctx.after if a[0] == "fetch"]
    teamapply.run_after(conn, ctx)                                # 커밋 뒤 — 재개·알림
    return body


def _pages(conn, after, seen=None, *, quiet=False, now=None):
    """`more` 가 거짓일 때까지 → (넣은 변경 수, 끝까지 받았나)."""
    n = 0
    while True:
        body = _page(conn, after, seen, quiet=quiet, now=now)
        if body is None:
            return n, False
        n += len(body["changes"])
        nxt = int(body["next"])
        if not body.get("more"):
            return n, True
        if nxt <= after:
            _warn(f"받기 커서가 나아가지 않는다(after={after}, next={nxt}) — 이번 받기를 멈춘다")
            return n, False
        after = nxt


def pull_once(conn, *, now=None):
    """`team.cursor` 다음부터 `more` 가 거짓일 때까지 받는다 → 넣은 변경 수. 다 받았으면 `team.last_pull` 을 적고
    끊김 표시를 지우고, 첫 따라잡기였으면 `team.caught_up='1'` 을 세운다."""
    quiet = not _caught_up(conn)
    n, done = _pages(conn, int(teamsync.setting(conn, "team.cursor") or 0), quiet=quiet, now=now)
    if done:
        teamsync.set_setting(conn, "team.last_pull", teamsync.now_str(now))
        if quiet:
            teamsync.set_setting(conn, "team.caught_up", "1")
        teamsync.mark_up(conn)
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


def resync(conn, *, now=None):
    """커서 0 부터 모두 덮어 받는다(보내기는 `team.resync='1'` 동안 쉰다) → 서버에 없는 팀 기록(`team.orphans` 에도
    적는다). 도중에 끊기면 None — 표시가 남아 다음 바퀴가 다시 한다. 따라잡은 사본이면 새 것을 알리고, 아직 첫
    따라잡기 중이면 그때처럼 조용히 넣는다(`team.caught_up` 은 건드리지 않는다)."""
    teamsync.set_setting(conn, "team.cursor", "0")
    seen = set()
    _n, done = _pages(conn, 0, seen, quiet=not _caught_up(conn), now=now)
    if not done:
        return None
    orphans = _orphans(conn, seen)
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
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)                     # 원자 교체 — 반쯤 쓰인 본문을 열지 않게


def _set_state(conn, kind, fid, state, *, bump=False):
    with conn:
        conn.execute(f"UPDATE team_fetch SET state=?{', tries=tries+1' if bump else ''} WHERE kind=? AND id=?",
                     (state, kind, fid))


def _fetch_one(conn, kind, fid, iid, sha, *, now=None):
    """본문 하나 → `"done"`·`"bad"`(sha 가 다르다·받을 수 없는 응답)·`"stop"`(끊김·거절·다시 받기 표시가 섰다).
    디스크에 이미 같은 sha 의 본문이 있으면 받지 않는다."""
    prefix, header, path_for = _BLOB[kind]
    path = path_for(iid, fid)
    if sha and _sha_of_file(path) == sha:
        _set_state(conn, kind, fid, "done")
        return "done"
    code, body, headers = teamsync.api(conn, "GET", f"{prefix}/{int(fid)}", timeout=teamsync.BLOB_TIMEOUT)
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


def fetch_now(conn, kind, id, *, now=None):  # noqa: A002 — 계약 이름(spec 3.7)
    """화면이 본문을 열 때 — 그 본문을 지금 받는다 → 디스크에 맞는 본문이 있게 됐나. 끊김·거절 동안은 기다리지 않고
    거짓. 줄이 없으면 메타 행에서 이슈·sha 를 읽어 줄을 세운다."""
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
    if sha and _sha_of_file(_BLOB[kind][2](r["issue_id"], fid)) == sha:
        _set_state(conn, kind, fid, "done")
        return True
    if not teamsync.can_talk(conn, now):
        return False
    return _fetch_one(conn, kind, fid, r["issue_id"], sha, now=now) == "done"
