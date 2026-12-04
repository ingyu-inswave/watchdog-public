"""사람·실행기 관리 API — 팀 콘솔 P3(이슈 #1157)의 `/api/people…`·`/api/executors…`.

팀 모드에서만 받는다(개인 모드는 콘솔이 이 모듈을 아예 부르지 않아 두 경로는 옛 사슬의 404 그대로다).
`get(path)`·`post(path, form)` 은 `(상태 코드, 사전)` 을 돌려주고, 콘솔이 JSON 으로 낸다. 응답 형식·헤더 토큰(CSRF)
검사·로그는 콘솔의 몫이고, **권한은 이 모듈이 `auth.require` 로 잰다**(라우트 진입의 `post_perm` 이 동작 단위를
먼저 재고, 여기서 「남의 것인가」 같은 대상 단위를 마저 잰다).

- `auth.Forbidden` 은 잡지 않는다 — 콘솔의 한 자리(`_send_forbidden`)가 403 으로 바꾼다. 잡는 것은 사람 층이
  던진 `ValueError` 계열뿐이고 `require` 는 그 try 밖에 있다.
- 평문 실행기 토큰은 `executors/new` 응답의 `token` 한 칸에만 실린다. 목록(`GET /api/executors`)은 해시 칸도
  싣지 않는다(`people.list_executors`).
- 변경 POST 는 **쿠키 세션**으로만 받는다(`_cookie_principal`). 실행기 토큰은 멤버 상한이라도 자기 주인의
  실행기를 더 찍어 내는 길이 되면 안 된다(토큰이 새면 새 토큰이 번식한다).
"""
import auth
import people
import tracker

PEOPLE = "/api/people"
EXECUTORS = "/api/executors"
POST_PREFIXES = ("/api/people/", "/api/executors/")

NAME_MAX = 64


def owns_get(path):
    """GET 으로 받는 경로(정확 일치 둘)."""
    return path in (PEOPLE, EXECUTORS)


def owns_post(path):
    """POST 로 받는 경로(접두 둘 — 모르는 동작은 `post` 가 404 로 낸다)."""
    return path.startswith(POST_PREFIXES)


def _first(form, key):
    vals = form.get(key) or [""]
    return (vals[0] or "").strip()


def _person(row):
    return {"id": row["id"], "login": row["github_login"], "name": row["name"], "role": row["role"],
            "disabled": bool(row["disabled"]), "bound": row["github_id"] is not None,
            "last_login": row["last_login"], "created": row["created"]}


def _executor(row, me):
    return {"id": row["id"], "user_id": row["user_id"], "owner": row["owner_login"],
            "owner_name": row["owner_name"], "name": row["name"], "created": row["created"],
            "revoked_at": row["revoked_at"], "last_beat": row["last_beat"],
            "is_default": bool(row["is_default"]), "mine": row["user_id"] == me}


def _err(code, msg):
    return code, {"error": msg}


def _cookie_principal():
    """변경 요청의 주체 — 쿠키 세션만. 아니면 Forbidden."""
    p = auth.current()
    if p.via != "cookie" or p.user_id is None:
        raise auth.Forbidden("cookie-session")
    return p


# ── GET ─────────────────────────────────────────────────────────────────────

def get(path):
    """`GET /api/people`(view) · `GET /api/executors`(view — 자기 것, 관리자는 전부)."""
    auth.require("view")
    p = auth.current()
    conn = tracker.connect()
    try:
        if path == PEOPLE:
            return 200, {"people": [_person(r) for r in people.list_people(conn)]}
        owner = None if people.can(p, "executor.any") else p.user_id
        rows = people.list_executors(conn, owner=owner)
        return 200, {"executors": [_executor(r, p.user_id) for r in rows]}
    finally:
        conn.close()


# ── POST ────────────────────────────────────────────────────────────────────

def post(path, form):
    """`POST /api/people/add|role|disable|enable`(people.admin) ·
    `POST /api/executors/new|revoke|default`(executor.own — new 는 자기 몫만(R25), revoke 는 남의 것이면 executor.any,
    default 는 주인만)."""
    if path.startswith("/api/people/"):
        action = path[len("/api/people/"):]
        handler = _PEOPLE_ACTIONS.get(action)
        need = "people.admin"
    else:
        action = path[len("/api/executors/"):]
        handler = _EXECUTOR_ACTIONS.get(action)
        need = "executor.own"
    auth.require(need)
    p = _cookie_principal()
    if handler is None:
        return _err(404, "잘못된 경로")
    conn = tracker.connect()
    try:
        return handler(conn, p, form)
    finally:
        conn.close()


def _target(conn, form):
    """`id` 또는 `login` 으로 가리킨 사람 행 — 없으면 None."""
    raw = _first(form, "id")
    if raw:
        row = people.get(conn, int(raw)) if raw.isdecimal() else None
        return row if row is not None and row["kind"] == "person" else None
    return people.by_login(conn, _first(form, "login"))


def _people_add(conn, p, form):
    try:
        uid = people.add(conn, _first(form, "login"), role=_first(form, "role") or "member",
                         name=_first(form, "name"))
    except people.DuplicateError as e:
        return _err(409, str(e))
    except ValueError as e:
        return _err(400, str(e))
    return 200, {"ok": True, "person": _person(people.get(conn, uid))}


def _people_change(fn):
    """role·disable·enable 가 나눠 쓰는 꼴 — 대상을 찾고 `fn(conn, 대상 행, form)` 을 부른다.
    마지막 관리자 거절(R23)은 409, 그 밖의 값 오류는 400, 대상 없음은 404."""
    def run(conn, p, form):
        row = _target(conn, form)
        if row is None:
            return _err(404, "그런 사람이 없다")
        try:
            fn(conn, row, form)
        except people.LastAdminError as e:
            return _err(409, str(e))
        except ValueError as e:
            return _err(400, str(e))
        return 200, {"ok": True, "person": _person(people.get(conn, row["id"]))}
    return run


_PEOPLE_ACTIONS = {
    "add": _people_add,
    "role": _people_change(lambda conn, row, form: people.set_role(conn, row["id"], _first(form, "role"))),
    "disable": _people_change(lambda conn, row, form: people.set_disabled(conn, row["id"], True)),
    "enable": _people_change(lambda conn, row, form: people.set_disabled(conn, row["id"], False)),
}


def _executors_new(conn, p, form):
    name = _first(form, "name")
    if not name or len(name) > NAME_MAX:
        return _err(400, f"실행기 이름은 1~{NAME_MAX}자다")
    # R25 — HTTP 발급은 요청한 사람 자기 몫뿐이다. 실행기 토큰은 그 주인으로 풀리는 자격이라(auth._resolve) 남의 몫
    # 토큰을 쥐면 그 사람 행세를 한다. 관리자도 예외 없다 — 남의 몫 발급은 콘솔 머신 셸 CLI 만(`executor token new --user`).
    # 이름이 있는 사람인지 아닌지도 가르지 않는다(없는 아이디도 403 — 존재 여부를 안 알린다).
    login = _first(form, "login")
    if login:
        target = people.by_login(conn, login)
        if target is None or target["id"] != p.user_id:
            raise auth.Forbidden("executor.new.other")
    owner = p.user_id
    try:
        eid, token = people.executor_new(conn, owner, name)
    except ValueError as e:
        return _err(400, str(e))
    return 200, {"ok": True, "id": eid, "token": token}


def _executors_revoke(conn, p, form):
    eid = _first(form, "id")
    row = people.executor_get(conn, eid) if eid else None
    if row is None or row["user_id"] != p.user_id:
        auth.require("executor.any")           # 남의 것(또는 없는 것)은 관리자만 — 멤버에겐 존재 여부도 안 알린다
    if row is None:
        return _err(404, "그런 실행기가 없다")
    return 200, {"ok": True, "revoked": people.executor_revoke(conn, eid, by=p.user_id)}


def _executors_default(conn, p, form):
    eid = _first(form, "id")
    if eid:
        row = people.executor_get(conn, eid)
        if row is None:
            return _err(404, "그런 실행기가 없다")
        if row["user_id"] != p.user_id:        # 주인만 — 관리자도 남의 것은 못 고른다
            raise auth.Forbidden("executor.default")
    try:
        people.set_default_executor(conn, p.user_id, eid)
    except ValueError as e:
        return _err(400, str(e))
    return 200, {"ok": True, "default": eid}


_EXECUTOR_ACTIONS = {"new": _executors_new, "revoke": _executors_revoke, "default": _executors_default}
