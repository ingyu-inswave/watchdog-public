"""팀 기본값·잠금의 콘솔 쪽 사본(이슈 #20575, 설계서 `specs/2026-12-20-team-install-20569-design.md` 7절) — 받기·채우기·떠나기·걸기·풀기.

서버가 든 걸린 칸(`console_setting`)을 이 콘솔은 설정 표의 `team.srv.cs.<키>` 행으로 사본해 둔다. 행의 글은 JSON
`{"value","mode","by","at","seq"}` 이고 `mode` 는 `default`·`lock`, 풀린 자리는 `{"mode":"","seq":n}` 표지로 남는다 — 지우지 않는 까닭은
옛 `upsert` 일지가 뒤늦게 와서 풀린 칸을 되살리지 못하게 하려는 것이다. 값의 차례(잠금 → 내 값 → 팀 기본값 → 공장값)는 `defaults.resolve` 한 곳이다.

| 쓰는 곳 | 함수 |
|---|---|
| 받기 | `apply_change`(`teamapply.apply` 의 개체 `console_setting`)·`swap`(`teampull.resync` 의 끝 — 새 세대의 값으로 한 번에 갈아 끼운다) |
| 채우기 | `fill` — `GET /console-settings` 한 번. `teamsync.run_cycle`(`cs_api` 가 빌 때)·`teamsync.join`(첫 받기 앞)·`teamjobs.tick`(10분)이 부른다. 모르는 개체를 건너뛴 옛 콘솔이 올라온 뒤와 새 토큰의 `cs_seen` 을 이 길이 잡는다 |
| 떠나기 | `forget` — `teamsync.leave` 가 사본과 `cs_api`·`cs_head` 를 지운다(그러면 잠그기 전 내 값으로 돌아온다) |
| 걸기·풀기 | `set_team`·`clear_team`(관리자만, 서버 먼저 `teamsync.remote_first`)·`can_set`·`rows` — 설정 화면이 읽는다 |
| 데우기 | `warm`·`warm_if_changed` — 값이 바뀌면 설정 값에 기댄 캐시(`desk`·`phoneslot`·`subbrake`·`findlist`·`mymenu` 의 메뉴 이름)를 다시 데운다 |

받은 순번(`seq`)은 일지 순번이다. 사본보다 작은 일지는 버린다(자기 콘솔이 답으로 사본을 먼저 고치면 받기 커서는 뒤에 있다). 사본은 늘 채우기로
시작하고 일지는 그 뒤 것만 듣는다(`cs_head`) — 첫 합류와 다시 받기는 일지를 처음부터 다시 읽는데, 그것을 차례로 넣으면 쪽 사이나 끊긴 자리에서
이미 풀린 옛 잠금이 듣는다. 순번은 세대가 바뀌면 작아지므로 `cs_head` 가 없는 동안(다시 받는 중)에는 견주지 않는다. 쓰기는 모두 쓰기 잠금을 쥐고
떠났는지 다시 본 뒤에 한다(`_writing`). 사본이 이 콘솔이 아는 칸이고 칸의 꼴에 맞는지는 읽을 때 가린다(`rows`·`defaults.resolve`)."""
import contextlib
import json
import sys
import urllib.parse
import uuid

import defaults
import teamrange
import tracker
import view

PREFIX = defaults.TEAM_PREFIX                 # `team.srv.cs.` — 사본 행의 머리
API_KEY = "team.srv.cs_api"                   # `ok`(끝점을 안다)·`old`(서버가 모른다 — 404) — 비었으면 아직 안 물었다
HEAD_KEY = "team.srv.cs_head"                 # 사본이 맞춘 일지 순번 — 이 번호까지는 사본에 다 셌다. 없으면 사본의 순번을 믿지 않는다(아직 안 채웠다·다시 받는 중)
ENTITY = "console_setting"
MODES = ("default", "lock")
_LAST_PRINT = [None]                          # `warm_if_changed` 가 이 프로세스에서 마지막으로 본 사본 지문(None = 아직 안 봤다)

KNOCK_SEC = 3                                 # 끊김 표시를 두드려 보는 기다림(초) — 뒤이은 걸기와 합쳐 화면의 20초 안에 든다
OLD_MSG = "서버와 관제소의 판이 다를 수 있다"
DOWN_MSG = "팀 서버가 답하지 않는다"
REFUSED_MSG = "팀 서버가 연결을 거절했다"
NOT_ADMIN_MSG = "이제 팀 관리자가 아니다"


# ── 사본 행 ───────────────────────────────────────────────────────────

def _prefix_end():
    return defaults._prefix_end(PREFIX)


def _read(conn, key):
    """사본 행 하나 → 사전, 없거나 깨졌으면 None."""
    r = conn.execute("SELECT value FROM setting WHERE key=?", (PREFIX + key,)).fetchone()
    if r is None:
        return None
    try:
        d = json.loads(r[0])
    except (TypeError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def _seq(d):
    """사본 행의 순번 — 없으면 -1(어떤 일지든 덮을 수 있다)."""
    n = d.get("seq") if d else None
    return n if isinstance(n, int) and not isinstance(n, bool) else -1


def _put_row(conn, key, d):
    """사본 행 하나를 쓴다 — 커밋하지 않는다. `updated` 는 값이나 방식이 바뀐 때만 고친다: 보기 칸은 이것이 문서의 `data-view-at` 이라,
    바뀐 것 없는 10분 채우기가 올리면 폰이 못 남긴 값을 버린다. 처음 보는 풀린 자리 표지도 바뀐 것이 아니다."""
    cur = _read(conn, key) or {"mode": ""}
    same = (cur.get("mode"), cur.get("value")) == (d["mode"], d.get("value"))
    seen = view.shot(conn) if key in view.KEYS else None
    with defaults.said_since(conn, key):
        conn.execute("INSERT INTO setting(key, value, updated) VALUES(?, ?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value"
                     + ("" if same else ", updated=excluded.updated"),
                     (PREFIX + key, json.dumps(d, ensure_ascii=False), "" if same else tracker._now()))
    if seen:
        view.settle(conn, seen)


def _head(conn):
    """사본이 맞춘 일지 순번(`HEAD_KEY`) — 없으면 None(사본의 순번을 믿지 않는다)."""
    try:
        return int(tracker.setting_get(conn, HEAD_KEY, ""))
    except ValueError:
        return None


@contextlib.contextmanager
def _writing(conn, *, staying=True):
    """사본을 고치는 트랜잭션 — 쓰기 잠금을 쥐고 떠났는지 다시 본 뒤 몸통을 돌리고 커밋한다. 떠났으면 `teamsync.Left`(아무것도 안 바뀐다).
    서버 답을 기다리는 사이 떠나기가 끝났으면 그 답이 지운 사본을 되살리기 때문이다. 순번을 읽고 쓰는 사이에 받기가 끼는 것도 이 잠금이 막는다.
    `staying=False` 는 떠나는 쪽이 쓴다(떠났는지 안 본다)."""
    import teamsync
    conn.execute("BEGIN IMMEDIATE")
    try:
        if staying:
            teamsync.refuse_if_left(conn)
        yield
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def _set_raw(conn, key, value):
    """설정 한 행 — 커밋하지 않는다."""
    conn.execute("INSERT INTO setting(key, value, updated) VALUES(?, ?, ?)"
                 " ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated=excluded.updated", (key, str(value), tracker._now()))


def _keys(conn):
    """사본 행이 있는 칸(풀린 자리 표지 포함)."""
    return {r[0][len(PREFIX):] for r in conn.execute("SELECT key FROM setting WHERE key >= ? AND key < ?", (PREFIX, _prefix_end()))}


def _copy_of(row, seq, by="", at=""):
    """서버 행(`console_setting` 의 `data`·끝점 답의 행) → 사본 행. 행이 없거나 꼴이 틀렸거나 `mode` 가 모르는 글이면 풀린 자리 표지."""
    if (isinstance(row, dict) and row.get("mode") in MODES and isinstance(row.get("value"), str)):
        return {"value": row["value"], "mode": row["mode"], "by": str(row.get("by") or by or ""),
                "at": str(row.get("updated") or at or ""), "seq": seq}
    return {"mode": "", "seq": seq}


# ── 받기 ──────────────────────────────────────────────────────────────

def apply_change(conn, change, ctx):
    """일지 한 줄(개체 `console_setting`)을 사본에 넣는다 — 커밋하지 않는다(호출자가 `teamschema.applying` 안에서 부른다).
    `upsert` 는 건 뒤의 행을, `delete`(와 꼴 밖)는 풀린 자리 표지를 둔다. 사본이 이미 센 일지(`cs_head` 이하)와 그 칸의 순번보다 작은 일지는
    버린다. 다시 받는 중(`ctx.seen` 이 있음)이면 사본은 안 고치고 `ctx.held` 에 모은다(`swap` 이 끝에서 바꾼다). 아직 안 채웠으면(`cs_head` 없음)
    넣지 않고 `cs_api` 를 비워 다음 바퀴가 채우게 한다 — 일지만으로는 그 앞에 무엇이 걸리고 풀렸는지 모른다."""
    key = change.get("id")
    if not isinstance(key, str) or not key:
        return
    seq = int(change.get("seq") or 0)
    row = None if change.get("op") == "delete" else change.get("data")
    new = _copy_of(row, seq, by=change.get("by") or "", at=change.get("at") or "")
    if ctx is not None and ctx.seen is not None:
        ctx.seen.add((ENTITY, key))
        if ctx.held is not None:
            ctx.held[key] = new
        return
    head = _head(conn)
    if head is None:
        conn.execute("DELETE FROM setting WHERE key=?", (API_KEY,))
    elif seq > head and _seq(_read(conn, key)) <= seq:
        _put_row(conn, key, new)


def swap(conn, held, head):
    """다시 받기의 끝 — 새 세대의 일지에서 모은 마지막 값(`held` = `{키: 사본 행}`)으로 사본을 한 번에 갈아 끼우고 `head`(받은 데까지의 순번)를
    `cs_head` 로 적는다. 새 세대에 없거나 풀린 칸의 행은 지운다. 앞 세대의 순번은 견주지 않는다 — 다시 받는 사이 채우기가 이미 새 세대로
    갈아 끼웠으면(`cs_head` 가 다시 섰다) 그때만 더 새로운 쪽을 둔다."""
    import teamsync
    try:
        with _writing(conn):
            now = _head(conn)
            if now is not None and now >= head:
                return
            seen = view.shot(conn)
            for key in sorted(_keys(conn) | set(held)):
                if now is not None and _seq(_read(conn, key)) > head:
                    continue
                new = held.get(key)
                if new is not None and new["mode"]:
                    _put_row(conn, key, new)
                else:
                    with defaults.said_since(conn, key):
                        conn.execute("DELETE FROM setting WHERE key=?", (PREFIX + key,))
            view.settle(conn, seen)
            _set_raw(conn, HEAD_KEY, head)
    except teamsync.Left:
        pass


# ── 채우기·떠나기 ─────────────────────────────────────────────────────

def api_state(conn):
    """서버의 팀 값 끝점 — `ok`·`old`·빈 글(아직 못 물었다)."""
    return tracker.setting_get(conn, API_KEY, "")


def _set_api(conn, value):
    import teamsync
    if tracker.setting_get(conn, API_KEY, "") == value:
        return
    try:
        with _writing(conn):
            _set_raw(conn, API_KEY, value)
    except teamsync.Left:
        pass


def fill(conn):
    """`GET /console-settings` 한 번으로 사본을 채운다 → `"ok"`·`"old"`(404 — 서버가 끝점을 모른다, 사본은 안 건드린다)·`"down"`(못 닿았다·거절·
    다시 받기 표시·떠남 — 사본은 그대로다. 거절(401·426)·세대 바뀜(410·409)은 `teamsync.on_http_fail` 이 상태를 고치고, 못 닿음·5xx 는 끊김 표시를 안 남긴다).
    순번은 답의 `head` 를 쓰고 `cs_head` 로도 적는다 — 사본의 순번이 `head` 이하인 칸만 덮고(그 사이 자기 콘솔이 더 새 답으로 고친 칸은 둔다),
    `cs_head` 가 없었으면 견주지 않고 갈아 끼운다. 목록에 없는 칸은 풀린 자리 표지로 만든다. 사본 행이 있었던 칸만 표지가 된다. 합류 안 한 콘솔이나 사본 DB 면 부르지 않는다."""
    import teamsync
    if not teamsync.can_talk(conn):
        return "down"
    epoch, had = teamsync.epoch(conn), _head(conn)
    code, body, headers = teamsync.api(conn, "GET", "/console-settings", timeout=teamsync.JSON_TIMEOUT)
    if code != 200:
        if code == 404:
            _set_api(conn, "old")
            return "old"
        if code in (401, 426, 410, 409):            # 거절·세대 바뀜은 사본 전체의 상태라 고친다. 못 닿음·5xx 는 이 덤 끝점 하나가 받기 전체를
            teamsync.on_http_fail(conn, code, body, headers)   # 끊지 않게 둔다 — 정말 끊겼으면 다음 받기·보내기가 같은 자리에서 알린다
        return "down"
    teamsync.mark_up(conn)
    head, listed = (body.get("head"), body.get("settings")) if isinstance(body, dict) else (None, None)
    if isinstance(head, bool) or not isinstance(head, int) or not isinstance(listed, list):
        _set_api(conn, "old")                      # 꼴이 다른 서버는 끝점을 모르는 것과 같게 다룬다
        return "old"
    by_key = {r["key"]: r for r in listed if isinstance(r, dict) and isinstance(r.get("key"), str) and r["key"]}
    try:
        with _writing(conn):                       # 받는 사이 떠났으면 지운 사본을 되살리지 않는다
            now = _head(conn)
            if teamsync.epoch(conn) != epoch or (had is not None and now is None):
                return "down"                      # 받는 사이 세대가 바뀌었다·다시 받기가 시작됐다 — 이 답은 앞 세대 것일 수 있다
            if now is None or now <= head:         # 늦게 온 옛 답이면 넣지 않는다
                have = _keys(conn)
                for key in sorted(have | set(by_key)):
                    if now is not None and _seq(_read(conn, key)) > head:
                        continue
                    new = _copy_of(by_key.get(key), head)
                    if key not in have and new["mode"] == "":
                        continue
                    _put_row(conn, key, new)
                _set_raw(conn, HEAD_KEY, head)
            # 처음 채우는 사이 다른 프로세스의 받기가 이 답보다 뒤의 일지를 지나갔다 — 그 일지는 `apply_change` 가 안 넣었으니 한 번 더 채운다
            passed = now is None and int(tracker.setting_get(conn, "team.cursor", "0") or 0) > head
            _set_raw(conn, API_KEY, "" if passed else "ok")
    except teamsync.Left:
        return "down"
    return "ok"


def forget(conn):
    """사본 행과 `cs_api`·`cs_head` 를 지운다(팀을 떠날 때) — 그러면 값은 내 값이나 공장값으로 돌아온다. 보기 칸이 바뀌었으면 그때를 남긴다
    (`view.settle`) — 안 남기면 브라우저가 기기 사본의 팀 테마를 계속 쓴다. 커밋한다."""
    with _writing(conn, staying=False):
        seen = view.shot(conn)
        with defaults.said_since(conn, "said.gate"):
            conn.execute("DELETE FROM setting WHERE (key >= ? AND key < ?) OR key IN (?, ?)",
                         (PREFIX, _prefix_end(), API_KEY, HEAD_KEY))
        view.settle(conn, seen)


# ── 읽기 ──────────────────────────────────────────────────────────────

def rows(conn):
    """지금 듣는 팀 값 `{키: {"value","mode","by","at"}}` — 이 콘솔이 아는 칸이고 그 칸의 꼴에 맞는 것만(풀린 자리 표지·깨진 글은 뺀다)."""
    out = {}
    for key, text in conn.execute("SELECT key, value FROM setting WHERE key >= ? AND key < ? ORDER BY key",
                                  (PREFIX, _prefix_end())).fetchall():
        k = key[len(PREFIX):]
        try:
            s = defaults.spec(k)
        except KeyError:
            continue
        t = defaults._team_of(s, text)
        if t is not None:
            out[k] = t
    return out


def can_set(conn):
    """이 콘솔에서 팀 값을 걸 수 있나 — 합류했고(떠나지 않았고), 서버가 끝점을 알고(`cs_api == "ok"`), 내가 팀 관리자다."""
    import teamjobs
    return (teamrange.joined(conn) and tracker.setting_get(conn, "team.state", "") != "left"
            and api_state(conn) == "ok" and teamjobs.i_am_admin(conn))


# ── 걸기·풀기 ─────────────────────────────────────────────────────────

def _say(r):
    """실패 한 번 → 까닭 글(화면이 「걸지 못했다 — …」 「풀지 못했다 — …」 머리를 붙인다, 결정서 2·3절)."""
    if r.code == 403:
        return NOT_ADMIN_MSG
    if r.code in (400, 404):
        return OLD_MSG
    if r.reason == "refused":
        return REFUSED_MSG
    if r.code == 0 or r.reason in ("down", "net"):
        return DOWN_MSG
    return f"팀 서버가 받지 않았다(코드 {r.code})"


def _knock(conn):
    """끊김 표시가 서 있으면 서버가 살아났나 한 번 두드려 보고, 답하면 표시를 지운다. 표시는 뒤에서 도는 받기가 쉬는 시간이라 5분까지
    길어지는데, 사람이 「다시 하기」를 누른 때에 그것을 지키면 살아난 서버에 묻지도 않고 「답하지 않는다」고 말한다. 답이 없으면 표시와
    실패 수를 그대로 둔다 — 여러 번 눌러도 쉬는 시간이 늘지 않는다."""
    import teamsync
    if conn.in_transaction or not teamsync.setting(conn, "team.down_until") or teamsync.can_talk(conn):
        return
    if (teamsync.setting(conn, "team.state") or "ok") == "ok" and teamsync.api(conn, "GET", "/health", timeout=KNOCK_SEC)[0] == 200:
        teamsync.mark_up(conn)


def _post(conn, key, tail, payload):
    import teamjobs
    import teamsync
    _knock(conn)
    try:                                                       # 부르기 앞에 사본이 맞춘 순번 — 답은 적어도 그 뒤의 모습이다
        before = max(int(teamsync.setting(conn, "team.cursor") or 0), _head(conn) or 0)
    except ValueError:
        before = 0
    op_id = f"{teamsync.pc(conn) or 'pc'}-cs-{uuid.uuid4().hex[:12]}"
    raw = json.dumps({"op_id": op_id, **payload}, ensure_ascii=False).encode("utf-8")
    r = teamsync.remote_first(conn, "POST", f"/console-settings/{urllib.parse.quote(key, safe='')}{tail}",
                              op_id=op_id, json_bytes=raw)
    if r.ok and isinstance(r.body, dict) and "setting" in r.body:
        row, prev, seq = r.body["setting"], r.body.get("prev"), r.body.get("seq")
        if isinstance(seq, bool) or not isinstance(seq, int):      # 바뀐 것이 없다 — 부르는 사이 받기가 넣은 더 새 값은 덮지 않는다
            seq = before
        try:
            with _writing(conn):
                if _head(conn) is None or _seq(_read(conn, key)) <= seq:   # 사본이 더 새로우면 덮지 않는다(받기가 먼저 따라잡았다)
                    _put_row(conn, key, _copy_of(row, seq))
        except teamsync.Left:                                      # 답을 기다리는 사이 떠났다 — 서버에는 걸렸지만 사본은 두지 않는다
            return {"ok": True, "msg": "", "code": r.code, "row": row, "prev": prev}
        teamjobs._set(conn, teamjobs.ROLE_KEY, "admin")
        return {"ok": True, "msg": "", "code": r.code, "row": row, "prev": prev}
    if r.code == 404:
        _set_api(conn, "old")
    if r.code == 403:
        teamjobs._set(conn, teamjobs.ROLE_KEY, "member")
    return {"ok": False, "msg": _say(r), "code": r.code, "row": None, "prev": None}


def set_team(conn, key, value, mode, *, label, shown, note):
    """팀에 건다(`mode` 는 `default`·`lock`) → `{"ok","msg","code","row","prev"}`. 성공하면 답의 행으로 사본을 바로 고치고 역할을
    관리자로 적는다. `row` 는 건 뒤의 서버 행, `prev` 는 바로 앞 행(없으면 None — 화면의 「되돌리기」가 쓴다). 실패하면 사본은 그대로고
    `msg` 가 까닭이다(403 이면 역할을 팀원으로 적는다, 404 면 `cs_api` 를 `old` 로)."""
    return _post(conn, key, "", {"value": value, "mode": mode, "label": label, "shown": shown, "note": note})


def clear_team(conn, key):
    """팀에서 푼다 → `set_team` 과 같은 꼴(`row` 는 늘 None). 성공하면 사본에 풀린 자리 표지를 둔다."""
    return _post(conn, key, "/clear", {})


# ── 데우기 ────────────────────────────────────────────────────────────

def warm(conn=None, *, find=False):
    """설정 값에 기댄 캐시 데우기 — `settings_page.handle_save` 가 저장 끝에 하던 것 그대로다. `find` 는 `search.find.*` 칸이 바뀐 때만
    참이다(`findlist.mark_stale` — 색인기가 다시 지을 때까지 검색 창이 알린다). 모듈은 함수 안에서 싣는다 — `desk` 가 싣는 상태 표시줄이
    `settings_page` 를 싣는다."""
    import desk
    import findlist
    import mymenu
    import phoneslot
    import subbrake
    desk.warm_window(conn)                 # 데스크톱 창을 여는 꼴(이슈 #20433) → ui 캐시
    desk.warm_popout(conn)                 # 따로 창 설정 두 키(이슈 #20297) → ui 캐시
    phoneslot.warm(conn)                   # 폰 하단 끝 단추에 둘 것(이슈 #20544) → ui 캐시
    if find:
        findlist.mark_stale()              # 검색 창에 싣기(이슈 #20485 6-1)
    subbrake.export(conn)                  # subagent 맥락 다섯 칸(이슈 #20341)과 세션의 기본 상한 → 훅이 읽는 파일
    mymenu.warm(conn)                      # 팀에 건 메뉴·묶음 이름(이슈 #20622) → ui 캐시


def _print(conn):
    """사본의 지문 — 쓸 수 있는 행(`mode` 가 걸린 것)의 `{키: (값, 모드)}`. 순번·건 사람·때는 값이 아니라 안 센다."""
    out = {}
    for key, text in conn.execute("SELECT key, value FROM setting WHERE key >= ? AND key < ? ORDER BY key",
                                  (PREFIX, _prefix_end())):
        try:
            d = json.loads(text)
        except (TypeError, ValueError):
            continue
        if isinstance(d, dict) and d.get("mode") in MODES:
            out[key[len(PREFIX):]] = (d.get("value"), d["mode"])
    return out


def warm_if_changed(conn):
    """사본 지문이 이 프로세스가 마지막으로 본 것과 다르면 데운다(CLI 로 떠나거나 합류한 때·받기·채우기가 값을 바꿨다) → 데웠으면 True.
    이 프로세스가 처음 보는 지문이면 데우되 `search.find.*` 는 건드리지 않는다(콘솔 기동이 이미 색인을 짓는다)."""
    now = _print(conn)
    before = _LAST_PRINT[0]
    if before is not None and now == before:
        return False
    old = before or {}
    changed = {k for k in set(now) | set(old) if now.get(k) != old.get(k)}
    _LAST_PRINT[0] = now
    warm(conn, find=any(k.startswith("search.find.") for k in changed))
    return True

