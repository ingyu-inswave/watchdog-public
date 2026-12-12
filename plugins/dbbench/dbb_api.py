"""DB 작업대 토큰 POST API(이슈 #20183 설계 3.3·5·6·8·9.1) — 라우트 함수 16개와 다리 하나·트랜잭션 상태 하나.

라우트 함수는 `fn(path, form, token="") -> (code, 본문 글, CTYPE)` 다. 토큰은 콘솔 어댑터가 먼저 잰다(틀리면 403).
응답 형식 `CTYPE` 은 사외 길 주소 바꾸기의 대상 형식이 아니다(`config.outside_text_type` 거짓) — 결과 표의 값이 화면에 닿기 전에 바뀌지 않는다.
요청 본문은 화면이 `application/x-dbbench-form` 으로 보내 되돌리기(`config.outside_unrewrite_body`)도 비킨다.

모든 응답에 `ok` 가 있다. 오류는 `{ok:false, error, sql_state?, vendor_code?, expired?, timeout?, unknown?, tx_pending?, …}` 이고
코드는 400 입력·DB 오류 · 404 연결 없음 · 409 드라이버 없음·다리 설치 문제·반영 대기 확인 · 502 다리 고장 · 504 시간 초과·기한 지남이다.
`unknown` 은 결과를 모르는 쓰기(시간 초과·다리 죽음)다 — 그 연결은 다리에 다시 물어 풀릴 때까지 반영 대기로 본다.
연결에 닿는 사용자 요청은 모두 `dbb_tx.Tx.call` 을 지난다(읽기·메타도 활동이다). 연결 시험(`test`)과 읽기 길(`read`)만 임시 칸이라 다리로 바로 간다.
`tx`(한 연결의 상태)를 싣는 응답은 그 연결의 알림을 꺼낸다(한 번만 보인다) — 화면은 받은 `tx` 를 늘 반영해야 한다.
다리 오류 글은 응답에 싣기 전에 그 연결의 비밀번호를 `***` 로 바꾼다(`dbb_store.scrub`).
`ssh` 칸이 찬 연결은 다리로 보내기 직전 SSH 터널(`dbb_tunnel`)을 보장하고 `127.0.0.1:<지역 포트>` 로 붙는다 — 터널은 다리가 내려가면 함께 내린다.
`config`·`sitecfg` 는 함수 안에서만 읽는다(시험이 갈아 끼운다). 이슈 DB·팀 모듈은 import 하지 않는다.
"""
import json
import os
import re
import secrets
import threading
import time

import dbb_bridge
import dbb_drivers
import dbb_sql
import dbb_store
import dbb_tunnel
import dbb_tx

CTYPE = "application/x-dbbench+json; charset=utf-8"
QUERY_MAX_BYTES = 1024 * 1024
UPDATE_MAX_BYTES = 1024 * 1024
CLOB_EDIT_MAX = 64 * 1024            # 셀 값 utf-8 바이트 상한(설계 9.1)
META_MS = 30_000
DATA_LIMIT = (1, 10_000, 200)        # (최소, 최대, 기본)
QUERY_ROWS = (1, 10_000, 500)
QUERY_SEC = (1, 600, 30)
READ_OPS = ("query", "schemas", "tables", "columns")

PENDING_EDIT_MSG = "반영 안 된 변경이 있는 연결이다 — 고치면 먼저 롤백한다"
PENDING_DELETE_MSG = "반영 안 된 변경이 있는 연결이다 — 지우면 먼저 롤백한다"
CHANGE_TEXT_MAX = 200                # 변경 보기용 옛 값·새 값은 여기서 자른다(다리에는 새 값 전부가 간다)
_CID_RE = re.compile(r"[A-Za-z0-9_-]{1,16}")
_SAVE_FIELDS = ("id", "name", "engine", "host", "port", "database", "user", "options", "url_mode", "url", "repo",
                "secret", "clear_secret", "ssh")
_BRIDGE_FIELDS = ("engine", "host", "port", "database", "user", "options", "url_mode", "url", "ssh")   # 다리 연결 지문에 닿는 칸
_ERR_KEYS = ("rolled_back", "undone", "count", "warnings", "committed_before", "maybe_committed")  # 오류 본문으로 옮기는 표지

_LOCK = threading.Lock()
_BRIDGE = None
_TX = None
_TUNNELS = None                      # SSH 터널 묶음 — 첫 터널 연결 때 만든다(`get_tunnels`)
_CIDS_LOCK = threading.Lock()
_CIDS = {}                           # 화면이 지은 cid → 진행 중 다리 요청 id


class _Fail(Exception):
    """라우트 안에서 바로 (code, 오류 본문) 으로 끝낸다."""

    def __init__(self, code, error, **extra):
        super().__init__(error)
        self.code = code
        self.body = {"ok": False, "error": error, **extra}


# ---------------------------------------------------------------- 다리 하나

def _site_java() -> str:
    import sitecfg
    return sitecfg.section("dbbench").get("java") or ""


def get_bridge() -> dbb_bridge.Bridge:
    """콘솔 하나에 다리 하나(잠금 아래). 만들기만 하고 띄우지 않는다 — 첫 `call` 이 띄운다.

    설치 점검은 `Bridge` 가 띄우기 직전에 요청 엔진으로 한다(엔진 하나가 빠졌다고 다른 엔진을 막지 않는다).
    JDK 는 띄울 때마다 다시 찾는다(설치 명령을 돌린 뒤 콘솔을 다시 띄우지 않아도 된다). 여유 `GRACE_MS` 는 만들 때 읽는다.
    고리 셋(`hold`·`on_late`·`on_dead`)은 이 다리가 지금 쥔 다리일 때만 지금의 `Tx` 에 닿는다 — 내린 옛 다리의 늦은 답·EOF 가
    새 상태를 건드리지 않게(요청 id 는 다리마다 1 부터라 겹친다). 고리는 `Tx` 를 만들지 않는다(없으면 잡힌 연결도 없다).
    `on_down` 은 이 다리가 지금 쥔 다리이고 떠 있지 않을 때만 터널을 모두 내린다 — 다음 요청이 먼저 새 다리를 띄운 뒤 늦게 온
    옛 고리가 새 다리의 터널을 내리지 않게. 터널 묶음이 없으면 만들지 않는다. 다리 잠금 밖에서 불리고 `_LOCK` 도 쥔 채
    `close_all` 하지 않는다(터널 묶음 잠금은 열기를 5초까지 기다린다).
    """
    global _BRIDGE
    with _LOCK:
        if _BRIDGE is None:
            site_java = _site_java()
            me = {}

            def spawn():
                java = dbb_drivers.find_java(site_java=site_java)
                if not java:
                    raise OSError("JDK 17 이상을 못 찾았다")
                return dbb_bridge.spawn_jvm(java, dbb_drivers.classpath())

            def mine():
                return _TX if _BRIDGE is me.get("b") else None

            def hold():
                t = mine()
                return bool(t is not None and t.held())

            def on_late(resp):
                t = mine()
                if t is not None:
                    t.on_late(resp)

            def on_dead():
                t = mine()
                if t is not None:
                    t.on_dead()

            def on_down():
                with _LOCK:
                    tun = _TUNNELS if _BRIDGE is me.get("b") else None
                if tun is not None and not me["b"].alive():
                    tun.close_all()

            _BRIDGE = me["b"] = dbb_bridge.Bridge(spawn, site_java=site_java, grace_ms=dbb_bridge.GRACE_MS,
                                                  hold=hold, on_late=on_late, on_dead=on_dead, on_down=on_down)
        return _BRIDGE


def get_tx() -> dbb_tx.Tx:
    """콘솔 하나에 트랜잭션 상태 하나(잠금 아래, 첫 사용 때 만든다). 다리는 부를 때마다 `get_bridge()` 로 찾는다."""
    global _TX
    with _LOCK:
        if _TX is None:
            _TX = dbb_tx.Tx(lambda: get_bridge(), idle_ms=dbb_tx.idle_ms_from_env())
        return _TX


def get_tunnels() -> dbb_tunnel.Tunnels:
    """콘솔 하나에 SSH 터널 묶음 하나(잠금 아래, 첫 사용 때 만든다)."""
    global _TUNNELS
    with _LOCK:
        if _TUNNELS is None:
            _TUNNELS = dbb_tunnel.Tunnels()
        return _TUNNELS


def reset_bridge() -> None:
    """시험용 — 쥔 다리와 트랜잭션 상태를 함께 stop 하고 비운다. 터널도 모두 내리고 묶음을 비운다(다리를 내린 뒤).

    둘은 같이 버린다 — 새 다리의 요청 id 는 1 부터 다시 세는데 옛 `Tx` 는 「반영한 마지막 id」를 기억해
    새 다리의 쓰기 답을 옛 답으로 보고 버린다(열린 트랜잭션이 「깨끗함」으로 보인다).
    """
    global _BRIDGE, _TX, _TUNNELS
    with _LOCK:
        b, _BRIDGE = _BRIDGE, None
        t, _TX = _TX, None
        tun, _TUNNELS = _TUNNELS, None
    with _CIDS_LOCK:
        _CIDS.clear()
    if t is not None:
        t.stop()
    if b is not None:
        b.stop()
    if tun is not None:
        tun.close_all()


# ---------------------------------------------------------------- 폼·응답

def _val(form, name) -> str:
    return form.get(name, [""])[0]


def _int(form, name, bounds) -> int:
    lo, hi, default = bounds
    raw = _val(form, name).strip()
    if not raw:
        return default
    if not raw.isascii() or not raw.lstrip("-").isdigit():
        raise _Fail(400, f"{name} 은 정수여야 한다")
    return max(lo, min(hi, int(raw)))


def _json(code, obj):
    try:
        text = json.dumps(obj, ensure_ascii=False)
        text.encode("utf-8")
    except UnicodeEncodeError:           # 짝 없는 서로게이트 — \u 이스케이프로 낸다
        text = json.dumps(obj)
    return code, text, CTYPE


def _route(fn):
    def handle(path, form, token=""):
        try:
            return _json(200, {"ok": True, **fn(form)})
        except _Fail as e:
            return _json(e.code, e.body)
        except (dbb_store.StoreError, dbb_sql.SqlError) as e:
            return _json(400, {"ok": False, "error": str(e)})
    handle.__name__ = fn.__name__
    handle.__doc__ = fn.__doc__
    return handle


def _repos() -> dict:
    import config
    return {k: (v.get("label") if isinstance(v, dict) else None) or k for k, v in config.MERGE_REPOS.items()}


def _saved(form) -> dict:
    cid = _val(form, "id").strip()
    if not cid:
        raise _Fail(400, "연결 id 가 없다")
    row = dbb_store.get_conn(cid)
    if row is None:
        raise _Fail(404, f"없는 연결이다: {cid}")
    return row


def _ready(engine) -> None:
    """드라이버 jar 가 없으면 다리를 부르지 않고 409(`engine_status` 는 파일 있음만 본다)."""
    st = dbb_drivers.engine_status().get(engine) or {}
    if not st.get("ready"):
        raise _Fail(409, st.get("hint") or f"{dbb_sql.LABEL.get(engine, engine)} 드라이버가 준비되지 않았다. "
                                          f"{dbb_drivers.install_hint()}")


def _guard(secret, fn, *args, **kw) -> dict:
    """다리 예외를 `_Fail` 로 — 409 설치 · 504 시간 초과(`timeout`) · 502 다리 고장. 결과를 모르는 쓰기면 `unknown`."""
    try:
        return fn(*args, **kw)
    except dbb_bridge.BridgeUnavailable as e:
        raise _Fail(409, dbb_store.scrub(str(e), secret)) from None
    except dbb_bridge.BridgeTimeout as e:
        extra = {"unknown": True} if getattr(e, "unknown", False) else {}
        raise _Fail(504, dbb_store.scrub(str(e), secret), timeout=True, **extra) from None
    except dbb_bridge.BridgeDead as e:
        extra = {"unknown": True} if getattr(e, "unknown", False) else {}
        raise _Fail(502, dbb_store.scrub(str(e), secret), **extra) from None


def _answer(resp, secret, notice=None) -> dict:
    """다리 응답 → 결과 dict(성공) 또는 `_Fail`(ok 거짓 — 400, 기한 지남 504).

    오류 본문에는 표지(`_ERR_KEYS`)와 맨 위 `tx_pending` 을 옮긴다. `notice(칸)` 를 주면 결과·오류 칸에 맨 위 `tx_pending` 을
    합쳐 불러, 빈 글이 아니면 `notice` 로 싣는다(쿼리 뒤 한 줄 — 오류에도 싣는다).
    """
    if resp.get("ok"):
        result = dict(resp.get("result") or {})
        if notice is not None:
            text = notice({**result, "tx_pending": resp.get("tx_pending")})
            if text:
                result["notice"] = text
        return result
    err = resp.get("error") or {}
    extra = {k: err[k] for k in ("sql_state", "vendor_code") if err.get(k) not in (None, "", 0)}   # 0 은 「코드 없음」이다
    extra.update({k: err[k] for k in _ERR_KEYS if err.get(k) is not None})
    extra["tx_pending"] = bool(resp.get("tx_pending"))
    if notice is not None:
        text = notice({**err, "tx_pending": resp.get("tx_pending")})
        if text:
            extra["notice"] = text
    message = dbb_store.scrub(str(err.get("message") or "다리가 이유 없이 거절했다"), secret)
    if err.get("expired"):
        raise _Fail(504, message, expired=True, **extra)
    raise _Fail(400, message, **extra)


def _bridge_call(op, row, secret, *, conn_id, exec_ms, write=False, change=None, on_id=None, notice=None,
                 via_tx=True, **args) -> dict:
    """연결 요청 하나 — `Tx.call` 을 지나 다리로 가고 결과 dict 를 돌려준다. 실패는 `_Fail`(글은 비밀번호를 가린다).

    `via_tx=False` 는 임시 연결 칸(연결 시험)이다 — 트랜잭션 상태에 남지 않게 다리로 바로 간다.
    `ssh` 칸이 찬 연결은 여기서 터널을 보장하고 `127.0.0.1:<지역 포트>` 로 붙는다(지역 포트는 그 셋에 고정이라 다리의 연결 지문이
    그대로다). 터널이 안 열리면 다리를 부르지 않고 502. 연결에 닿는 요청은 모두 이 한 곳을 지난다.
    """
    _ready(row["engine"])
    if row.get("ssh"):
        try:
            local = get_tunnels().ensure(row["ssh"], row["host"], int(row["port"]))
        except dbb_tunnel.TunnelError as e:
            raise _Fail(502, dbb_store.scrub(str(e), secret)) from None
        row = {**row, "host": "127.0.0.1", "port": local}
    conn = dbb_store.bridge_conn(row, secret)
    if via_tx:
        resp = _guard(secret, get_tx().call, conn_id, op, conn=conn, exec_ms=exec_ms, write=write, change=change,
                      on_id=on_id, **args)
    else:
        resp = _guard(secret, get_bridge().call, op, conn_id=conn_id, conn=conn, exec_ms=exec_ms, on_id=on_id, **args)
    return _answer(resp, secret, notice)


def _close_quiet(conn_id) -> None:
    """다리 연결 칸 하나를 닫는다 — 떠 있을 때만(닫자고 띄우지 않는다). 실패는 삼킨다."""
    b = get_bridge()
    if not b.alive():
        return
    try:
        b.call("close", conn_id=conn_id, exec_ms=META_MS)
    except dbb_bridge.BridgeError:
        pass


# ---------------------------------------------------------------- 라우트

def _bridge_state() -> dict:
    """화면용 다리 준비 표지 — JDK·컴파일본·판 도장만 본다(jar 해시는 재지 않는다. 띄우기 직전 점검이 잰다)."""
    hint = dbb_drivers.install_hint()
    java = dbb_drivers.find_java(site_java=_site_java())
    if not java or not os.access(java, os.X_OK):
        return {"ready": False, "hint": f"JDK 17 이상을 못 찾았다. {hint}"}
    classes = dbb_drivers.classes_dir()
    try:
        with open(os.path.join(classes, "VERSION"), encoding="utf-8") as f:
            stamp = f.read().strip()
    except OSError:
        stamp = None
    if not os.path.isfile(os.path.join(classes, "DbBridge.class")) or stamp != dbb_bridge.BRIDGE_VERSION:
        return {"ready": False, "hint": f"다리(DbBridge)가 설치되지 않았거나 판이 다르다. {hint}"}
    return {"ready": True, "hint": ""}


@_route
def engines(form):
    """엔진 여섯과 드라이버 준비 상태, 다리 준비 표지."""
    status = dbb_drivers.engine_status()
    rows = []
    for key in dbb_sql.ENGINES:
        st = status.get(key) or {}
        rows.append({"key": key, "label": dbb_sql.LABEL[key], "port": dbb_sql.PORT[key], "ready": bool(st.get("ready")),
                     "version": st.get("version") or "", "source": st.get("source") or "", "hint": st.get("hint") or ""})
    return {"engines": rows, "bridge": _bridge_state()}


@_route
def conns(form):
    """연결 목록. `repo` 가 빈 값·`*` 이면 전체, `@shared` 면 공용만, 키면 그 키 + 공용. 등록에서 빠진 키도 숨기지 않는다."""
    repos = _repos()
    want = _val(form, "repo").strip()
    rows = dbb_store.list_conns()
    if want == "@shared":
        rows = [r for r in rows if not r.get("repo")]
    elif want and want != "*":
        rows = [r for r in rows if not r.get("repo") or r.get("repo") == want]
    unknown = sorted({r["repo"] for r in dbb_store.list_conns() if r.get("repo") and r["repo"] not in repos})
    return {"conns": [dbb_store.public_row(r, has_secret=dbb_store.has_secret(r["id"])) for r in rows],
            "repos": [{"key": k, "label": label} for k, label in repos.items()],
            "unknown_repos": unknown}


def _touches_bridge(old, fields) -> bool:
    """고친 칸이 다리 연결 지문에 닿나 — 닿으면 다리가 그 칸을 새로 열어 반영 대기가 사라진다. 이름·저장소만이면 거짓.

    값은 저장할 때와 같은 다듬기(`_validate`)를 거쳐 견준다(빈 포트 = 기본 포트). 비밀번호 칸은 비지 않았거나 지우기면 닿는다.
    """
    new = dbb_store._validate(fields, set(_repos()))
    if any(new.get(k) != old.get(k) for k in _BRIDGE_FIELDS):
        return True
    return bool(fields.get("secret")) or fields.get("clear_secret") == "1"


def _held(cid) -> bool:
    return cid in get_tx().held()


@_route
def conn_save(form):
    """새로 저장하거나 고친다. 비밀번호 칸이 비면 그대로, `clear_secret=1` 이면 지운다.

    반영 대기·모름인 연결의 다리에 닿는 칸을 고치면 `confirm_rollback=1` 없이는 409·`need_confirm` 이다. 확인이 오면
    조용히 롤백한 뒤 저장하고, 롤백이 안 되면 저장하지 않는다(502).
    """
    fields = {k: _val(form, k) for k in _SAVE_FIELDS}
    cid = fields["id"].strip()
    old = dbb_store.get_conn(cid) if cid else None
    if old is not None and _held(cid) and _touches_bridge(old, fields):
        if _val(form, "confirm_rollback") != "1":
            raise _Fail(409, PENDING_EDIT_MSG, need_confirm=True, tx_pending=True)
        if not get_tx().rollback_quiet(cid):
            raise _Fail(502, "롤백하지 못해 저장하지 않았다")
    return {"conn": dbb_store.save_conn(fields, repos=set(_repos()))}


@_route
def conn_delete(form):
    """지운다. 다리가 떠 있으면 그 연결 칸을 먼저 닫는다(다리가 롤백 뒤 닫는다). 트랜잭션 상태에서도 잊는다.

    반영 대기·모름인 연결은 `confirm_rollback=1` 없이는 409·`need_confirm` 이고, 확인이 오면 조용히 롤백 → 닫기 → 지우기 차례다.
    롤백이 안 되면 지우지 않는다(502) — 지운 뒤에는 그 칸을 자동 롤백할 상태가 남지 않는다.
    """
    cid = _val(form, "id").strip()
    if not cid:
        raise _Fail(400, "연결 id 가 없다")
    if dbb_store.get_conn(cid) is not None:
        if _held(cid):
            if _val(form, "confirm_rollback") != "1":
                raise _Fail(409, PENDING_DELETE_MSG, need_confirm=True, tx_pending=True)
            if not get_tx().rollback_quiet(cid):
                raise _Fail(502, "롤백하지 못해 지우지 않았다")
        _close_quiet(cid)
    deleted = dbb_store.delete_conn(cid)
    get_tx().drop(cid)
    return {"deleted": deleted}


@_route
def test(form):
    """연결 시험. 저장된 `id` 만 오면 그 연결, 엔진 칸까지 오면 저장 전 상자의 값(비밀번호가 비면 저장된 값)으로 연다.

    늘 임시 연결 칸(`t` + 8자)에서 열고 끝에 닫는다 — 저장된 연결의 열린 칸을 다시 쓰면 서버가 죽은 뒤에도 성공으로 보인다.
    """
    cid = _val(form, "id").strip()
    stored = _saved(form) if cid else None
    if _val(form, "engine").strip():
        fields = {k: _val(form, k) for k in _SAVE_FIELDS}
        row = dbb_store._validate(fields, set(_repos()) | {fields["repo"].strip()})   # 시험은 저장소 키를 따지지 않는다
        if _val(form, "clear_secret") == "1":
            secret = ""
        else:
            secret = _val(form, "secret") or (dbb_store.secret_of(cid) if stored else "")
    elif stored is not None:
        row, secret = stored, dbb_store.secret_of(cid)
    else:
        raise _Fail(400, "연결 id 나 연결 칸이 없다")
    return _temp_call("t", "test", row, secret, exec_ms=META_MS)


def _temp_call(prefix, op, row, secret, *, exec_ms, **args) -> dict:
    """임시 연결 칸(`prefix` + 8자) 하나에서 다리를 부르고 끝에 닫는다 — 트랜잭션 상태(`Tx`)에 남지 않는다.

    시간 초과면 연결을 여는 중일 수 있어 다리가 끊지 못한다 — 닫기는 뒤 스레드에서 줄 선다.
    """
    tmp = prefix + secrets.token_hex(4)
    try:
        result = _bridge_call(op, row, secret, conn_id=tmp, exec_ms=exec_ms, via_tx=False, **args)
    except _Fail as e:
        if e.body.get("timeout"):
            threading.Thread(target=_close_quiet, args=(tmp,), daemon=True, name="dbbench-close").start()
        else:
            _close_quiet(tmp)
        raise
    _close_quiet(tmp)
    return result


def _meta(op, form, **args):
    """메타·데이터 보기 — 읽기지만 활동이다(`Tx.call(write=False)` 가 자동 롤백 시계를 다시 건다)."""
    row = _saved(form)
    return _bridge_call(op, row, dbb_store.secret_of(row["id"]), conn_id=row["id"], exec_ms=META_MS, **args)


@_route
def schemas(form):
    """`{schemas, current}` — MySQL·MariaDB 는 카탈로그."""
    return _meta("schemas", form)


@_route
def tables(form):
    return _meta("tables", form, schema=_val(form, "schema"))


@_route
def columns(form):
    table = _val(form, "table")
    if not table:
        raise _Fail(400, "표 이름이 없다")
    return _meta("columns", form, schema=_val(form, "schema"), table=table)


@_route
def data(form):
    """데이터 보기 — 다리 `select` 결과 그대로(`limit` 행, `offset` 건너뜀)."""
    table = _val(form, "table")
    if not table:
        raise _Fail(400, "표 이름이 없다")
    limit = _int(form, "limit", DATA_LIMIT)
    raw = _val(form, "offset").strip() or "0"
    if not raw.isascii() or not raw.isdigit():
        raise _Fail(400, "offset 은 0 이상 정수여야 한다")
    return _meta("select", form, schema=_val(form, "schema"), table=table, limit=limit, offset=int(raw))


@_route
def query(form):
    """한 문장 실행. 판정이 `read` 가 아니면 쓰기다(시간 초과·다리 죽음이면 결과를 모른다). `cid` 로 취소를 겨눈다.

    결과와 오류 모두에 쿼리 뒤 한 줄 `notice`(tx-end·엔진 물음·DDL·autocommit 되끄기, 빈 글이면 없음)를 싣고,
    성공이면 그 연결의 `tx` 를 싣는다. 쓰기의 변경 목록 줄은 문장 앞 500자다.
    """
    row = _saved(form)
    verdict = dbb_sql.classify(_val(form, "sql"), row["engine"])
    max_rows = _int(form, "max_rows", QUERY_ROWS)
    timeout_s = _int(form, "timeout_s", QUERY_SEC)
    cid = _val(form, "cid")
    if cid and not _CID_RE.fullmatch(cid):
        raise _Fail(400, "cid 는 16자 안쪽 영문·숫자·`_`·`-` 여야 한다")
    tx = get_tx()
    was_held = row["id"] in tx.held()
    held = []

    def on_id(rid):
        if cid:
            with _CIDS_LOCK:
                _CIDS[cid] = rid
            held.append(rid)

    def notice(r):
        return dbb_tx.query_notice(verdict.kind, verdict.tx_end, r, was_held)

    try:
        result = _bridge_call("query", row, dbb_store.secret_of(row["id"]), conn_id=row["id"],
                              exec_ms=timeout_s * 1000, write=verdict.kind != "read",
                              change={"kind": "query", "sql": verdict.sql[:500]}, on_id=on_id, notice=notice,
                              sql=verdict.sql, kind=verdict.kind, tx_end=verdict.tx_end, block=verdict.block,
                              ask_engine=verdict.ask_engine, max_rows=max_rows)
    finally:
        if held:
            with _CIDS_LOCK:
                if _CIDS.get(cid) == held[0]:
                    del _CIDS[cid]
    return {"kind": verdict.kind, **result, "tx": tx.state(row["id"])}


@_route
def read(form):
    """세션용 읽기 길 — `op` 는 `READ_OPS` 하나. 늘 임시 칸(`r` + 8자)에서 열고 닫아 화면이 쥔 반영 대기·자동 롤백 시계를 건드리지 않는다.

    `query` 는 판정이 `read` 가 아니면 다리에 닿기 전에 400 이다(쓰기·세션 설정·tx-end·DDL 을 받지 않는다).
    기한은 모든 op 가 `timeout_s` 초다. `elapsed_ms` 는 라우트에 들어온 때부터 잰다(터널 여는 시간도 든다).
    """
    t0 = time.monotonic()
    op = _val(form, "op")
    if op not in READ_OPS:
        raise _Fail(400, "op 는 query·schemas·tables·columns 중 하나다")
    row = _saved(form)
    exec_ms = _int(form, "timeout_s", QUERY_SEC) * 1000
    args = {}
    if op == "query":
        verdict = dbb_sql.classify(_val(form, "sql"), row["engine"])
        if verdict.kind != "read":
            raise _Fail(400, f"읽기 길은 읽기만 받는다(판정: {verdict.kind})")
        args = {"sql": verdict.sql, "kind": "read", "tx_end": None, "block": verdict.block, "ask_engine": False,
                "max_rows": _int(form, "max_rows", QUERY_ROWS)}
    elif op == "tables":
        args = {"schema": _val(form, "schema")}
    elif op == "columns":
        table = _val(form, "table")
        if not table:
            raise _Fail(400, "표 이름이 없다")
        args = {"schema": _val(form, "schema"), "table": table}
    result = _temp_call("r", op, row, dbb_store.secret_of(row["id"]), exec_ms=exec_ms, **args)
    return {"op": op, **result, "elapsed_ms": int((time.monotonic() - t0) * 1000)}


def _cells(raw):
    """`pk`·`set` 칸 — JSON 객체(열 이름 → 글 또는 null)."""
    try:
        v = json.loads(raw)
    except ValueError:
        v = None
    if not isinstance(v, dict) or not all(isinstance(k, str) and (x is None or isinstance(x, str)) for k, x in v.items()):
        raise _Fail(400, "pk·set 은 JSON 객체(열 → 글)여야 한다")
    return v


@_route
def update_row(form):
    """셀 하나 고치기(설계 9.1) — 다리가 칸마다 savepoint 로 감싸 1행이 아니면 그 칸만 되돌린다. 응답 `{count, tx}`.

    다리를 부르기 전에 막는다(400): `pk`·`set` 꼴, 한 칸만, PK 열은 못 고침, PK 없는 표, 값 utf-8 이 `CLOB_EDIT_MAX` 초과.
    기한은 `dbb_tx.TX_MS`(부를 때 읽는다). 변경 목록 줄의 `sql` 은 다리가 지은 UPDATE 로 채운다.
    """
    row = _saved(form)
    table = _val(form, "table")
    if not table:
        raise _Fail(400, "표 이름이 없다")
    pk = _cells(_val(form, "pk"))
    cells = _cells(_val(form, "set"))
    if len(cells) != 1:
        raise _Fail(400, "한 번에 한 칸만 고친다")
    (column, after), = cells.items()
    if column in pk:
        raise _Fail(400, "PK 열은 고치지 않는다 — 고칠 행을 찾는 기준이다")
    if not pk:
        raise _Fail(400, "PK 가 없는 표는 고칠 수 없다")
    if after is not None and len(after.encode("utf-8", "surrogatepass")) > CLOB_EDIT_MAX:
        raise _Fail(400, "64KB 가 넘는 글은 여기서 고치지 않는다 — 쿼리 탭에서 UPDATE 로")
    schema = _val(form, "schema")
    change = {"kind": "cell", "schema": schema, "table": table, "pk": pk, "column": column,
              "before": _val(form, "before")[:CHANGE_TEXT_MAX],
              "after": None if after is None else after[:CHANGE_TEXT_MAX], "sql": None}
    result = _bridge_call("update_row", row, dbb_store.secret_of(row["id"]), conn_id=row["id"], exec_ms=dbb_tx.TX_MS,
                          write=True, change=change, schema=schema, table=table, pk=pk, set=cells)
    return {"count": result.get("count"), "tx": get_tx().state(row["id"])}


def _end(form, op) -> dict:
    """사용자 commit·rollback — 오류는 `_bridge_call` 과 같은 표로 바꾼다. `reason` 은 성공일 때만 싣는다."""
    cid = _val(form, "id").strip()
    if not cid:
        raise _Fail(400, "연결 id 가 없다")
    secret = dbb_store.secret_of(cid)
    tx = get_tx()
    resp = _guard(secret, tx.end, cid, op)
    result = _answer(resp, secret)
    return {**result, "reason": resp.get("reason"), "tx": tx.state(cid)}


@_route
def commit(form):
    """`{committed, was_pending, reason, tx}` — 반영할 것이 없었으면 `reason`(`auto-rollback`·`lost`·`nothing`), 아니면 null."""
    return _end(form, "commit")


@_route
def rollback(form):
    """`{rolled_back, was_pending, reason, tx}`."""
    return _end(form, "rollback")


@_route
def tx(form):
    """`{conns: {id: 상태}}` — 잡힌 연결과 알림 있는 연결 전부(+ `id`). 알림은 꺼낸다(한 번만 보인다)."""
    return get_tx().snapshot(_val(form, "id").strip() or None)


@_route
def cancel(form):
    """`cid` 로 진행 중 요청을 찾아 다리에 cancel 을 보낸다. 없으면 `none`.

    `state` 는 다리가 그 요청을 어디서 찾았는지(`running`·`queued`·`none`)일 뿐 끊었다는 뜻이 아니다 — 메타데이터 동작과
    연결을 여는 중에는 다리가 끊지 못하고 기한이 끝낸다. 끊겼는지는 그 요청의 답이 알린다.
    """
    cid = _val(form, "cid")
    with _CIDS_LOCK:
        rid = _CIDS.get(cid) if cid else None
    if rid is None:
        return {"state": "none"}
    try:
        resp = get_bridge().cancel(rid)
    except dbb_bridge.BridgeTimeout as e:
        raise _Fail(504, str(e), timeout=True) from None
    except dbb_bridge.BridgeDead as e:
        raise _Fail(502, str(e)) from None
    return {"state": (resp.get("result") or {}).get("state") or "none"}


ROUTES = (
    ("/dbbench/api/engines", engines, None),
    ("/dbbench/api/conns", conns, None),
    ("/dbbench/api/conn-save", conn_save, None),
    ("/dbbench/api/conn-delete", conn_delete, None),
    ("/dbbench/api/test", test, None),
    ("/dbbench/api/schemas", schemas, None),
    ("/dbbench/api/tables", tables, None),
    ("/dbbench/api/columns", columns, None),
    ("/dbbench/api/data", data, None),
    ("/dbbench/api/query", query, QUERY_MAX_BYTES),
    ("/dbbench/api/read", read, QUERY_MAX_BYTES),
    ("/dbbench/api/cancel", cancel, None),
    ("/dbbench/api/update-row", update_row, UPDATE_MAX_BYTES),
    ("/dbbench/api/commit", commit, None),
    ("/dbbench/api/rollback", rollback, None),
    ("/dbbench/api/tx", tx, None),
)
