"""팀 기본값과 잠금 끝점(이슈 #20575, 설계서 `specs/2026-12-20-team-install-20569-design.md` 7절).

| 끝점 | 누가 | 하는 일 |
|---|---|---|
| `GET /console-settings` | 사람 누구나 | `{"settings": [행…](updated 내림차순), "head": 일지 끝}` — 부른 토큰의 `cs_seen` 을 비었거나 하루가 지났을 때만 적는다 |
| `POST /console-settings/<키>` | 관리자 | 본문 `{op_id, value, mode, label?, shown?, note?, src?}` — 그 키를 건다 → `{"setting": 행, "prev": 앞 행 또는 null}` |
| `POST /console-settings/<키>/clear` | 관리자 | 본문 `{op_id, src?}` — 푼다 → `{"setting": null, "prev": 앞 행 또는 null}` |

- **서버는 칸의 뜻을 모른다.** 키·값·모드·이름표(`label`)·보일 글(`shown`)·메모(`note`)를 글로 들 뿐이다. 값을 어떻게 풀지(켬·끔 `0`·`1`
  따위)는 콘솔의 `defaults` 몫이다. `mode` 는 `default`(내 값이 없을 때 쓰는 값)와 `lock`(내 값을 덮는다) 둘이다.
- **관리자** 판정은 `people_srv.can_admin` — 관리자가 없는 서버는 켜진 사람 모두다. 아니면 403 `admin_only`.
- **쓰기 한 번.** `api.run_write` 를 지난다 — 같은 `op_id` 는 같은 답을 되풀이하고, 바뀐 것이 없으면(같은 값을 또 걸었다, 없는 키를
  풀었다) 일지 0행·`seq` null 이다. 같은 값을 다른 관리자가 다시 걸어도 「누가 걸었나」(`by`)는 그대로다.
- **일지.** 개체 `console_setting`, `op` 는 `upsert`·`delete`, `entity_id` 는 키. `upsert` 의 `data` 는 건 뒤의 행, **`delete` 의 `data` 는 풀린
  행 그대로**다(포털 「다시 걸기」가 `last_cleared` 로 읽는다).
- **글자 키 경로는 정수 디스패처를 안 지난다.** `api._dispatcher` 는 경로 조각을 번호로 바꾸므로, 접두 라우트 하나를 이 모듈의 `post` 가
  바로 받고 정규식으로 `<키>`·`<키>/clear` 를 가른다.
- **닿음 셈(`reach`).** 포털이 「몇 대가 받았나」를 보이는 데 쓴다. 센 토큰은 살아 있고(폐기 안 됨) 기계 토큰·요청 토큰이 아니고
  켜진 사람 것이며 한 번이라도 쓴 것이다. 받음은 `cs_seen` 이 비지 않고 `last_used >= updated` — 못 받은 토큰은 `why` 가 `old`(이 끝점을
  부른 적 없다 = 옛 판 관제소)·`soon`(방금까지 불렀다 — `last_used` 는 1분에 한 번만 적혀, 건 직후에는 멀쩡한 관제소도 이르다)·
  `away`(부른 적은 있는데 `ALIVE_S` 넘게 안 불렀다)다."""
import json
import re

import tracker

from server import api, conntoken, db, journal as jrn, people_srv
from server.app import ApiError

KEY_RE = re.compile(r"^[a-z][a-z0-9_.]{1,63}$")
PATH_RE = re.compile(rf"^{re.escape(api.API)}/console-settings/([^/]+)(/clear)?$")
MODES = ("default", "lock")
VALUE_MAX = 2000
LABEL_MAX = 200
SHOWN_MAX = 2000
NOTE_MAX = 500
ALIVE_S = 120                             # 이만큼 안에 불렀으면 끊긴 관제소가 아니다 — `last_used` 간격(`conntoken.TOUCH_SECONDS`)과 받기 주기를 더한 것보다 길다
SEEN_EVERY_S = 24 * 3600                 # `cs_seen` 을 다시 적는 간격 — 하루
TEXT_COLS = ("value", "mode", "label", "shown", "note")


def row(conn, key):
    return jrn.console_setting_row(conn, key)


def rows(conn):
    """걸린 칸 모두 — 고친 때(`updated`) 내림차순, 같은 때는 키 차례."""
    return [dict(r) for r in conn.execute(
        f"SELECT {', '.join(jrn.CONSOLE_SETTING_COLS)} FROM console_setting ORDER BY updated DESC, key")]


def put(conn, journal, key, value, mode, *, label="", shown="", note=""):
    """키를 건다(부르는 쪽의 트랜잭션 안) → `(건 뒤의 행, 앞 행 또는 None)`. 글 칸이 모두 같으면 아무것도 안 쓰고 일지도 안 싣는다
    (건 사람·때도 그대로). 아니면 `upsert` 한 행을 싣는다 — `fields` 는 바뀐 글 칸(새로 걸었으면 전부)."""
    prev = row(conn, key)
    new = {"value": value, "mode": mode, "label": label, "shown": shown, "note": note}
    if prev is not None and all(prev[c] == new[c] for c in TEXT_COLS):
        return prev, prev
    conn.execute(
        "INSERT INTO console_setting(key, value, mode, label, shown, note, by, updated) VALUES (?,?,?,?,?,?,?,?)"
        " ON CONFLICT(key) DO UPDATE SET value=excluded.value, mode=excluded.mode, label=excluded.label,"
        " shown=excluded.shown, note=excluded.note, by=excluded.by, updated=excluded.updated",
        (key, value, mode, label, shown, note, journal.login, tracker._now()))
    fields = [c for c in TEXT_COLS if prev is None or prev[c] != new[c]]
    journal.add("console_setting", "upsert", key, fields=fields, data=lambda: row(conn, key))
    return row(conn, key), prev


def clear(conn, journal, key):
    """키를 푼다(부르는 쪽의 트랜잭션 안) → `(None, 앞 행 또는 None)`. 걸린 적이 없으면 아무것도 안 한다. `delete` 일지의 `data` 는 풀린 행이다."""
    prev = row(conn, key)
    if prev is None:
        return None, None
    conn.execute("DELETE FROM console_setting WHERE key=?", (key,))
    journal.add("console_setting", "delete", key, data=prev)
    return None, prev


def last_cleared(conn):
    """마지막으로 푼 행(일지 `delete` 의 `data`). 그 뒤 그 키가 다시 걸렸으면 None — 「다시 걸기」는 안 풀린 칸에 뜨지 않는다."""
    r = conn.execute("SELECT entity_id, data FROM team_change WHERE entity='console_setting' AND op='delete'"
                     " ORDER BY seq DESC LIMIT 1").fetchone()
    if r is None or row(conn, r["entity_id"]) is not None:
        return None
    return json.loads(r["data"])


def reach(conn, updated):
    """`updated` 이후의 변경이 토큰마다 닿았나 → `{"got": n, "all": m, "missing": [{"login", "label", "why"}…]}`(로그인·토큰 차례)."""
    got, total, missing = 0, 0, []
    alive = conntoken._minus(tracker._now(), ALIVE_S)
    for t in conn.execute(
            "SELECT t.label, t.last_used, t.cs_seen, u.github_login FROM conn_token t JOIN user u ON u.id=t.user_id"
            " WHERE t.revoked_at='' AND t.scope='' AND u.kind='person' AND u.disabled=0 AND u.github_login<>''"
            " AND t.last_used<>'' ORDER BY u.github_login, t.id"):
        total += 1
        if t["cs_seen"] and t["last_used"] >= updated:
            got += 1
        else:
            missing.append({"login": t["github_login"], "label": t["label"],
                            "why": "old" if not t["cs_seen"] else "soon" if t["last_used"] >= alive else "away"})
    return {"got": got, "all": total, "missing": missing}


# ── 끝점 ──────────────────────────────────────────────────────────────

def _admin(ctx):
    if not people_srv.can_admin(ctx.conn, ctx.who.user_id):
        raise ApiError(403, "admin_only", "팀 서버 관리자만 팀 기본값과 잠금을 걸고 푼다")


def _key_of(key):
    if not KEY_RE.fullmatch(key):
        raise api.bad_request("키는 소문자로 시작하고 소문자·숫자·밑줄·점 2~64자다", ["key"])
    return key


def _text(body, name, limit, default=""):
    value = body.get(name, default)
    if not isinstance(value, str):
        raise api.bad_request(f"{name} 는 글이다", [name])
    if len(value) > limit:
        raise api.bad_request(f"{name} 는 {limit}자까지다", [name])
    return value


def get_settings(ctx):
    conn = ctx.conn
    now = tracker._now()
    seen = conn.execute("SELECT cs_seen FROM conn_token WHERE id=?", (ctx.who.token_id,)).fetchone()
    if seen is not None and (not seen[0] or seen[0] < conntoken._minus(now, SEEN_EVERY_S)):
        with db.tx(conn):
            conn.execute("UPDATE conn_token SET cs_seen=? WHERE id=?", (now, ctx.who.token_id))
    head = jrn.head(conn)                     # 줄보다 먼저 읽는다 — 뒤에 읽으면 그 사이 걸린 값이 옛 줄에 새 순번을 달고 나간다
    return api.ok(200, {"settings": rows(conn), "head": head}, conn)


def post(ctx):
    """`POST /console-settings/<키>` 와 `/<키>/clear` — 접두 라우트 하나가 받는다."""
    m = PATH_RE.match(ctx.req.path)
    if m is None:
        raise ApiError(404, "not_found", "없는 경로다")
    key, is_clear = m.group(1), m.group(2) is not None
    _admin(ctx)
    _key_of(key)
    if is_clear:
        raw, body = ctx.json({"op_id", "src"}, ("op_id",))
    else:
        raw, body = ctx.json({"op_id", "value", "mode", "label", "shown", "note", "src"}, ("op_id", "value", "mode"))
    op_id, src = api.op_id_of(body["op_id"]), api.src_of(body.get("src"))
    if is_clear:
        def work(j, _cleanup):
            _, prev = clear(ctx.conn, j, key)
            return 200, {"setting": None, "prev": prev}
    else:
        value = _text(body, "value", VALUE_MAX)
        mode = body["mode"]
        if mode not in MODES:
            raise api.bad_request("mode 는 default·lock 이다", ["mode"])
        label, shown, note = (_text(body, "label", LABEL_MAX), _text(body, "shown", SHOWN_MAX),
                              _text(body, "note", NOTE_MAX))

        def work(j, _cleanup):
            new, prev = put(ctx.conn, j, key, value, mode, label=label, shown=shown, note=note)
            return 200, {"setting": new, "prev": prev}
    return api.run_write(ctx, op_id, raw, src, work)
