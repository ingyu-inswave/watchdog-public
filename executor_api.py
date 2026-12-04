"""실행기 끝점 — 팀 콘솔 P4(이슈 #1159, 하위 설계 2 의 3·4절). **팀 모드만** 받는다(개인 모드는 콘솔이 이 모듈로
보내지 않아 지금처럼 404 다).

실행기 데몬은 바깥 연결을 받지 않고 콘솔에 묻기만 한다. 이 모듈이 받는 것:

- `POST /api/executor/hello` — 실행기 소개. `proto` 가 1 이 아니면 409.
- `GET  /api/executor/work?free=<n>&gate_free=<g>` — 긴 끌어오기. 일이 있으면 바로, 없으면 `HOLD_SEC` 까지 붙든다.
  `gate_free`(빈 게이트 자리, 없으면 0)는 `gate`·`merge_local` 을 내줄 수 있는 수다(`work.lease`).
- `POST /api/executor/work/<id>` — 일 상태 보고(`work.report`).
- `POST /api/executor/beat` — 맥박(15초). 세션 상태·세션 기록 증분·장부 미보고 결과를 싣는다(`beat`).
- `POST /api/executor/bye` — 꺼짐 알림(꺼짐 판정이 바로 offline).
- `POST /api/executor/repo` — 저장소 묶기(origin 주소로 등록 키를 찾는다).
- `POST /api/executor/default` — 이 실행기를 주인의 기본 실행기로(설치 `--default`, 이슈 #1267 T8).

주체는 늘 실행기 토큰(`via == "executor"`)이다 — 콘솔 진입의 경로 좁히기(`auth.path_allowed`)가 먼저 거르고,
`handle` 이 한 번 더 본다. 요청 몸의 실행기 id 는 믿지 않는다 — 토큰이 가리키는 실행기의 행만 쓴다.

긴 끌어오기는 **실행기마다 하나**만 붙든다(`_polls`). 같은 실행기가 새로 열면 앞의 것은 바로 빈 응답이다 — 콘솔
스레드를 붙드는 수가 실행기 수를 넘지 않는다. 같은 프로세스가 넣은 일은 `work.WAKE` 가 깨우고, 다른 프로세스(배치,
머지 워커)가 넣은 일은 `POLL_STEP` 마다의 DB 재검사가 잡는다.

세션 토큰(`launch`·`resume`·`session`)은 내주는 응답의 `payload.token` 에만 싣는다. DB 의 `work.payload` 에는 없다.

꺼짐 판정(하위 설계 2 의 10절)은 `state_of` 하나가 하고, 콘솔 안 1분 검사(`sweep`, 팀 모드 콘솔의 데몬 스레드)가
꺼짐 알림·묵은 `chat` 취소·임대 만료를 맡는다. 시각은 모두 콘솔이 받은 시각이다. 일 취소 라우트
(`POST /api/work/<id>/cancel`, 시킨 사람과 관리자)도 여기 둔다 — 「확인 불가 풀기」와 대기 취소다.
"""
import datetime
import json
import math
import re
import sys
import threading
import time
import traceback
import urllib.parse

import codeopen
import config
import merge_bundles
import people
import pool
import repos
import sessowner
import sesstoken
import tracker
import work

PREFIX = "/api/executor/"
PROTO = 1
HOLD_SEC = 25           # 긴 끌어오기 상한(전역 제약). 시험이 줄인다
POLL_STEP = 0.5         # DB 재검사 간격 — 다른 프로세스가 넣은 일은 WAKE 가 모른다
MAX_BYTES = 64 * 1024   # 본문 상한(맥박과 결과 보고만 `BEAT_MAX_BYTES`)
BEAT_PATH = PREFIX + "beat"
BEAT_MAX_BYTES = 1024 * 1024    # 맥박 하나의 상한(전역 제약 1MB). 실행기는 이보다 작게 모은다(F8)
# 콘솔에만 남기는 페이로드 칸 — 실행기에 내줄 때 뺀다. `session_row` 는 팀 모드 발사의 세션 행 값(`dispatch.run_claude`)
CONSOLE_ONLY = ("session_row",)
# 세션 토큰을 싣는 종류 — 발사 셋과, 끝난 세션을 되살릴 수 있는 `chat`(되살린 세션도 제 토큰이 있어야 CLI 를 쓴다.
# 앞 세션의 토큰 파일은 그 세션이 끝날 때 지워졌다, 정본 5.3). 소켓으로 닿은 대화는 id8 이 없어 토큰이 안 묶이고
# 다음 맥박에서 10분 뒤 죽음이 잡힌다(`sesstoken.mark_live`).
TOKEN_KINDS = work.LAUNCH_KINDS + ("chat",)
MIRROR_BYTES = 512 * 1024       # 세션 기록 거울 — 세션마다 마지막 512KB
# 꺼짐 문턱과 1분 검사 간격 — env 는 끝에서 끝 시험만 준다(`config.env_seconds`).
ONLINE_SEC = config.env_seconds("WATCHDOG_EXECUTOR_ONLINE_SEC", 45)     # 마지막 맥박이 이 안이면 online
OFFLINE_SEC = config.env_seconds("WATCHDOG_EXECUTOR_OFFLINE_SEC", 180)  # 이 넘으면 offline, 그 사이는 suspect
CHAT_TTL_SEC = 30 * 60          # 이보다 오래 못 넣은 `chat` 은 취소(3.8 — 늦게 닿은 말은 맥락이 어긋난다)
SWEEP_SEC = config.env_seconds("WATCHDOG_EXECUTOR_SWEEP_SEC", 60)      # 1분 검사 간격
MAX_LEASE_SEC = 86400   # `started` 보고가 늘려 달라는 임대 상한

# 계정 풀(#1163) — 고르기 문턱의 팀 설정 키와 기본값(전역 제약), 콘솔이 끈 계정(`pool.off.<실행기 id>`, JSON 목록),
# 풀 소진 알림을 낸 소진(`pool.exhausted_noted.<실행기 id>` = 처음 소진 시각, 그 실행기의 발사 `done` 이 지운다).
POOL_FIVE_KEY, POOL_SEVEN_KEY = "pool.five_hour_max", "pool.seven_day_max"
POOL_FIVE_DEFAULT, POOL_SEVEN_DEFAULT = 80.0, 90.0
POOL_OFF_PREFIX = "pool.off."
POOL_NOTED_PREFIX = "pool.exhausted_noted."
POOL_KINDS = work.LAUNCH_KINDS + ("oneshot",)      # 풀 계정으로 띄우는 종류 — 이 `done` 이 소진을 끝낸다
KST = datetime.timezone(datetime.timedelta(hours=9))

_HELLO_KEYS = {"proto": int, "version": str, "wd_bin": str, "docker": bool, "max_sessions": int,
               "allow_skip_perms": bool, "repos": list, "gate_max_parallel": int,
               # 그 머신 claude 설정의 무인 실행 승인(이슈 #1267 T7). 옛 실행기는 안 싣는다 — 칸 없음은 「모름」이다.
               "skip_perm_prompt_ok": bool}

# 실행기 id → 지금 붙들린 끌어오기의 놓기 신호.
_polls = {}
_polls_lock = threading.Lock()


class ApiError(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


def owns(path):
    return path.startswith(PREFIX)


_WORK_RESULT_RE = re.compile(r"^/api/executor/work/\d+$")


def max_bytes(path):
    """그 경로의 본문 상한 — 맥박과 결과 보고(`POST /api/executor/work/<id>`)는 1MB, 나머지는 64KB. 결과 보고가
    64KB 면 `diff` 결과(512KB 까지)가 413 으로 맥박에 밀리고, 이스케이프로 부풀면 맥박 상한에서 `failed` 로 줄어든다
    (Task 8 carry)."""
    return BEAT_MAX_BYTES if path == BEAT_PATH or _WORK_RESULT_RE.match(path or "") else MAX_BYTES


def handle(method, path, query, body, principal):
    """`(HTTP 코드, 응답 사전)`. `body` 는 POST 본문 바이트(GET 은 b""), `query` 는 `parse_qs` 사전."""
    if getattr(principal, "via", "") != "executor" or not principal.executor_id:
        return 401, {"error": "실행기 토큰이 필요하다"}
    eid = principal.executor_id
    sub = path[len(PREFIX):]
    try:
        if method == "GET":
            if sub == "work":
                return 200, poll(eid, _free(query), _free(query, "gate_free"))
            raise ApiError(404, f"없는 끝점: {path}")
        data = _json(body)
        if sub == "hello":
            return 200, hello(eid, data)
        if sub == "beat":
            return 200, beat(eid, data)
        if sub == "bye":
            return 200, bye(eid)
        if sub == "repo":
            return 200, bind_repo(eid, data)
        if sub == "default":
            return 200, make_default(eid)
        if sub.startswith("work/"):
            wid = sub[len("work/"):]
            if not wid.isdecimal():
                raise ApiError(404, f"없는 일: {wid}")
            return 200, report(eid, int(wid), data)
        raise ApiError(404, f"없는 끝점: {path}")
    except ApiError as e:
        return e.code, {"error": str(e)}


def _json(body):
    if not body:
        return {}
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ApiError(400, "본문이 JSON 이 아니다") from None
    if not isinstance(data, dict):
        raise ApiError(400, "본문은 JSON 객체여야 한다")
    return data


def _free(query, key="free"):
    raw = ((query or {}).get(key) or ["0"])[0]
    if not raw.isdecimal():
        raise ApiError(400, f"{key} 는 0 이상의 정수다: {raw!r}")
    return int(raw)


def _connect():
    return tracker.connect()


# ── hello·bye ─────────────────────────────────────────────────────────────

def hello(eid, data):
    if data.get("proto") != PROTO or isinstance(data.get("proto"), bool):
        raise ApiError(409, f"모르는 프로토콜: {data.get('proto')!r} — 이 콘솔은 {PROTO}")
    out = {}
    for key, typ in _HELLO_KEYS.items():
        if key not in data:
            continue
        val = data[key]
        if not isinstance(val, typ) or (typ is int and isinstance(val, bool)):
            raise ApiError(400, f"{key} 의 꼴이 아니다")
        if key == "repos" and not all(isinstance(r, str) for r in val):
            raise ApiError(400, "repos 는 글 목록이다")
        out[key] = val
    conn = _connect()
    try:
        conn.execute("UPDATE executor SET hello=?, last_beat=?, bye_at='' WHERE id=?",
                     (json.dumps(out, ensure_ascii=False), tracker._now(), eid))
        conn.commit()
        pool = pool_reply(conn, eid)
    finally:
        conn.close()
    # `unattended` — 공용 실행기면 데몬이 계정 풀을 켠다(#1163). `pool` — 고르기 문턱과 콘솔이 끈 계정.
    return {"ok": True, "executor": eid, "proto": PROTO, "unattended": pool["unattended"], "pool": pool}


def _open_default(conn, uid, eid):
    """주인 `uid` 의 기본 칸이 실행기 토큰으로 채워도 되는 자리인가 — 비었거나, 없는·폐기된 실행기를 가리키거나, 한 번도
    닿지 않은(hello·맥박이 없는) 실행기를 가리키거나, 이미 이 실행기다. 아니면 그 기본 실행기 행."""
    cur = conn.execute("SELECT default_executor FROM user WHERE id=?", (uid,)).fetchone()
    cur = (cur["default_executor"] if cur is not None else "") or ""
    if not cur or cur == eid:
        return None
    row = conn.execute("SELECT id, hello, last_beat FROM executor WHERE id=? AND revoked_at=''",
                       (cur,)).fetchone()
    if row is None or not (row["hello"] or row["last_beat"]):
        return None
    return row


def _first_beat_default(conn, eid):
    """첫 맥박(맥박만 쓰는 `slots_at` 이 아직 NULL 이던 때) — 주인의 기본 실행기가 비었거나 폐기된 실행기를 가리키면 이
    실행기로 채운다(이슈 #1267 T1). hello 가 아니라 맥박인 것은 설치 전 확인(`hello_once`)과 `bin/executor hello` 도
    hello 를 보내기 때문이다 — 그 확인만 하고 데몬을 안 띄운 실행기가 기본이 되면 발사가 아무도 안 가져가는 대기열에
    조용히 쌓인다. 공용 실행기(`unattended=1`)는 안 채운다 — 주인의 발사가 공용 실행기로 쏠린다.
    무엇이 터져도 삼키고 stderr 에 한 줄 — 맥박(장부 정산)은 이것 때문에 실패하지 않는다."""
    try:
        r = conn.execute("SELECT e.user_id, e.unattended, e.revoked_at, u.default_executor, u.kind"
                         " FROM executor e JOIN user u ON u.id = e.user_id WHERE e.id=?", (eid,)).fetchone()
        if r is None or r["unattended"] or r["revoked_at"] or r["kind"] != "person":
            return
        cur = r["default_executor"]
        if cur and conn.execute("SELECT 1 FROM executor WHERE id=? AND revoked_at=''", (cur,)).fetchone():
            return
        people.set_default_executor(conn, r["user_id"], eid)
    except Exception as e:                                  # noqa: BLE001
        print(f"[executor_api] 첫 맥박 기본 실행기 지정 실패({eid}): {type(e).__name__}: {e}",
              file=sys.stderr, flush=True)


# 409 글 — `bin/executor install` 이 응답 본문 앞 300바이트(`executor.Client._open`)만 읽어 JSON 으로 풀므로 가장 긴 실행기
# id(아이디 39자 + 이름 64자)를 넣어도 그 안에 든다(시험이 잰다).
DEFAULT_TAKEN = "기본 실행기가 이미 {id} 로 정해져 있다 — 바꾸려면 팀 콘솔 /setup 에서 「기본으로」를 눌러라"
DEFAULT_UNATTENDED = "공용 실행기는 실행기 토큰으로 기본이 되지 않는다 — 팀 콘솔 /setup 의 「기본으로」로 정해라"


def make_default(eid):
    """이 실행기를 주인의 기본 실행기로(`bin/executor install --default`, 이슈 #1267 T8). 실행기 토큰은
    `/api/executors/default` 에 닿지 않는다(`auth.path_allowed`) — 고를 수 있는 것은 토큰의 실행기 하나뿐이라 몸은 읽지
    않는다. 새어 나간 실행기 토큰 하나가 주인의 앞으로의 발사를 통째로 돌리지 못하게 **빈 자리만 채운다**
    (`_open_default`) — 닿은 살아 있는 다른 기본이 있으면 409 이고 사람은 `/setup` 「기본으로」로 바꾼다. 공용
    실행기(`unattended=1`)도 409 다 — 첫 맥박의 자동 지정(`_first_beat_default`)과 같은 선이다."""
    conn = _connect()
    try:
        r = conn.execute("SELECT user_id, unattended FROM executor WHERE id=?", (eid,)).fetchone()
        if r is None:
            raise ApiError(404, f"없는 실행기: {eid}")
        if r["unattended"]:
            raise ApiError(409, DEFAULT_UNATTENDED)
        taken = _open_default(conn, r["user_id"], eid)
        if taken is not None:
            raise ApiError(409, DEFAULT_TAKEN.format(id=taken["id"]))
        try:
            people.set_default_executor(conn, r["user_id"], eid)
        except ValueError as e:
            raise ApiError(409, str(e)) from None
    finally:
        conn.close()
    return {"ok": True, "executor": eid}


# ── 계정 풀(#1163) ───────────────────────────────────────────────────────────

def _pool_limit(conn, key, default):
    try:
        v = float(tracker.setting_get(conn, key, ""))
    except ValueError:
        return default
    return v if 0 < v <= 100 else default


def pool_reply(conn, eid):
    """hello·맥박 답의 `pool` 칸 — `{"five_hour_max", "seven_day_max", "off": [이름…], "unattended"}`. 설정 값이 꼴이
    아니면 기본값·빈 목록이다(실행기는 이 칸으로 고르고, 끈 계정을 후보에서 뺀다)."""
    try:
        off = json.loads(tracker.setting_get(conn, POOL_OFF_PREFIX + eid, "") or "[]")
    except ValueError:
        off = []
    row = conn.execute("SELECT unattended FROM executor WHERE id=?", (eid,)).fetchone()
    return {"five_hour_max": _pool_limit(conn, POOL_FIVE_KEY, POOL_FIVE_DEFAULT),
            "seven_day_max": _pool_limit(conn, POOL_SEVEN_KEY, POOL_SEVEN_DEFAULT),
            "off": [n for n in off if isinstance(n, str) and n] if isinstance(off, list) else [],
            "unattended": bool(row and row["unattended"])}


POOL_PATH = "/api/team/pool"
POOL_PREFIX = POOL_PATH + "/"


def owns_pool_get(path):
    return path == POOL_PATH


def owns_pool_post(path):
    return path.startswith(POOL_PREFIX)


def pool_get():
    """`GET /api/team/pool` — `(200, 사전)`. 공용 실행기(`unattended`)와 계정 줄이 있는 실행기를 내고, 줄마다 받은 시각
    (`received`)과 콘솔이 끈 표시(`off`)를 얹는다. 팀 멤버 읽기이고 권한은 콘솔이 쟀다."""
    now = tracker._now()
    conn = _connect()
    try:
        by_exec = {}
        for r in conn.execute("SELECT executor_id, data, received FROM executor_account ORDER BY name"):
            line = _loads(r["data"])
            line["received"] = r["received"]
            by_exec.setdefault(r["executor_id"], []).append(line)
        out = []
        for e in conn.execute("SELECT id, name, unattended, last_beat, bye_at FROM executor"
                              " WHERE revoked_at='' ORDER BY id"):
            if not e["unattended"] and e["id"] not in by_exec:
                continue
            off = set(pool_reply(conn, e["id"])["off"])
            lines = by_exec.get(e["id"], [])
            for line in lines:
                line["off"] = line.get("name") in off
            out.append({"id": e["id"], "name": e["name"], "online": state_of(e, now) == "online",
                        "accounts": lines})
        limits = pool_reply(conn, "")
    finally:
        conn.close()
    return 200, {"executors": out, "five_hour_max": limits["five_hour_max"], "seven_day_max": limits["seven_day_max"]}


def _limit_value(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 1 <= v <= 100:
        raise ApiError(400, "문턱은 1 이상 100 이하의 수다")
    return float(v)


def pool_post(path, body):
    """`POST /api/team/pool/limits`(본문 `{five_hour_max, seven_day_max}`)·`POST /api/team/pool/<실행기>/<이름>`
    (본문 `{on: bool}`) — `(코드, 사전)`. 관리자만이고 권한은 콘솔이 쟀다. 쓰는 것은 실행기 쪽이 맥박·hello 답에서
    읽는 같은 팀 설정 키(`pool_reply`)뿐이다 — 실행기에는 다음 맥박 답으로 닿는다."""
    rest = path[len(POOL_PREFIX):]
    try:
        data = _json(body)
        if rest == "limits":
            five, seven = _limit_value(data.get("five_hour_max")), _limit_value(data.get("seven_day_max"))
            conn = _connect()
            try:
                tracker.setting_set(conn, POOL_FIVE_KEY, five)
                tracker.setting_set(conn, POOL_SEVEN_KEY, seven)
            finally:
                conn.close()
            return 200, {"five_hour_max": five, "seven_day_max": seven}
        parts = [urllib.parse.unquote(p) for p in rest.split("/")]
        if len(parts) != 2 or not all(parts):
            raise ApiError(404, f"없는 끝점: {path}")
        eid, name = parts
        if not isinstance(data.get("on"), bool):
            raise ApiError(400, "on 은 참거짓이다")
        if not pool.NAME_RE.match(name):
            raise ApiError(400, "계정 이름의 꼴이 아니다")
        conn = _connect()
        try:
            if conn.execute("SELECT 1 FROM executor WHERE id=? AND revoked_at=''", (eid,)).fetchone() is None:
                raise ApiError(404, f"없는 실행기: {eid}")
            off = pool_reply(conn, eid)["off"]
            known = conn.execute("SELECT 1 FROM executor_account WHERE executor_id=? AND name=?",
                                 (eid, name)).fetchone()
            if not known and name not in off:
                raise ApiError(404, f"이 실행기가 보고한 적 없는 계정: {name}")
            off = [n for n in off if n != name] + ([] if data["on"] else [name])
            tracker.setting_set(conn, POOL_OFF_PREFIX + eid, json.dumps(off, ensure_ascii=False))
        finally:
            conn.close()
        return 200, {"executor": eid, "name": name, "on": data["on"], "off": off}
    except ApiError as e:
        return e.code, {"error": str(e)}


def _kst_when(iso):
    """재설정 시각의 KST `MM-DD HH:MM` — 7일 창 재설정은 며칠 뒤라 시각만 쓰면 오늘로 읽힌다."""
    try:
        return datetime.datetime.fromisoformat(iso).astimezone(KST).strftime("%m-%d %H:%M")
    except (TypeError, ValueError):
        return None


def exhausted_title(resets_at):
    when = _kst_when(resets_at)
    return f"풀 소진, 가장 이른 재설정 {when}" if when else "풀 소진, 재설정 시각 모름"


def _pool_episode(conn, eid, row, state, result):
    """보고 하나가 풀 소진 알림에 주는 몫 — 그 실행기의 첫 `held`(되돌려졌을 때)면 관리자(`_offline_recipients`)에게
    한 번 알리고, 발사(`POOL_KINDS`)의 `done` 이면 소진 표시를 지운다(다음 소진을 또 한 번 알린다). 알림은 표시를
    처음 적은 보고만 낸다(`INSERT OR IGNORE` — 5분마다 다시 나는 `held` 가 알림을 되풀이하지 않게). 실패는 남기기만
    한다 — 보고 자체는 이미 적혔다."""
    key = POOL_NOTED_PREFIX + eid
    try:
        if state == "held" and row["state"] == "queued":
            at = tracker._now()
            cur = conn.execute("INSERT OR IGNORE INTO setting(key,value,updated) VALUES(?,?,?)", (key, at, at))
            conn.commit()
            if cur.rowcount != 1:
                return
            ex = conn.execute("SELECT * FROM executor WHERE id=?", (eid,)).fetchone()
            if ex is None:
                return
            ex = dict(ex)
            import notify
            notify.emit("launch_blocked", exhausted_title(result.get("resets_at")),
                        body=f"공용 실행기 {ex['name'] or eid} ({eid}) 의 계정이 모두 문턱을 넘었거나 꺼졌다 — "
                             f"발사 일은 띄우지 않고 {work.HELD_RETRY_SEC // 60}분마다 다시 시도한다.",
                        prio=4, dedup=f"pool-exhausted:{eid}:{row['id']}:{at}", conn=conn,
                        to=_offline_recipients(conn, ex))
        elif state == "done" and row["state"] == "done" and row["kind"] in POOL_KINDS:
            conn.execute("DELETE FROM setting WHERE key=?", (key,))
            conn.commit()
    except Exception as e:                                      # noqa: BLE001
        print(f"[executor_api] 풀 소진 알림 처리 실패({eid}): {type(e).__name__}: {e}", file=sys.stderr, flush=True)


def bye(eid):
    conn = _connect()
    try:
        conn.execute("UPDATE executor SET bye_at=? WHERE id=?", (tracker._now(), eid))
        conn.commit()
    finally:
        conn.close()
    return {"ok": True}


# ── 긴 끌어오기 ───────────────────────────────────────────────────────────

def _claim(eid):
    """이 실행기의 끌어오기 자리를 차지한다. 앞의 것이 있으면 놓게 하고 깨운다."""
    ev = threading.Event()
    with _polls_lock:
        old = _polls.get(eid)
        _polls[eid] = ev
    if old is not None:
        old.set()
        with work.WAKE:
            work.WAKE.notify_all()
    return ev


def _release(eid, ev):
    with _polls_lock:
        if _polls.get(eid) is ev:
            del _polls[eid]


def poll(eid, free, gate_free=0):
    """일이 있으면 임대해 돌려준다(`work.lease` — 발사는 `free`, 게이트 자리는 `gate_free` 까지). 없으면 `WAKE` 를 기다리며 `POLL_STEP` 마다 DB 를 다시 본다(최대 `HOLD_SEC`).
    같은 실행기의 새 끌어오기가 오면 바로 빈 응답이다."""
    ev = _claim(eid)
    deadline = time.monotonic() + HOLD_SEC
    conn = _connect()
    try:
        while not ev.is_set():
            rows = work.lease(conn, eid, free=free, gate_free=gate_free)
            if rows:
                return {"work": [_out(conn, eid, r) for r in rows]}
            left = deadline - time.monotonic()
            if left <= 0:
                break
            with work.WAKE:
                if not ev.is_set():
                    work.WAKE.wait(min(POLL_STEP, left))
        return {"work": []}
    finally:
        conn.close()
        _release(eid, ev)


def _token_user(conn, requested_by):
    """세션 토큰의 사람 — 일을 시킨 사람 행(사람 꼴)이고, 사람이 없는 일(콘솔 안 자동 발사·배치)이면 클로드 행."""
    rb = (requested_by or "").strip()
    if rb.isdecimal():
        row = people.get(conn, int(rb))
        if row is not None and row["kind"] == "person":
            return row["id"]
    row = people.claude_user(conn)
    return row["id"] if row is not None else None


def _out(conn, eid, r):
    payload = {k: v for k, v in r["payload"].items() if k not in CONSOLE_ONLY}
    if r["kind"] in TOKEN_KINDS:
        payload["token"] = sesstoken.issue(
            conn, work_id=r["id"], issue_id=r["issue_id"],
            user_id=_token_user(conn, r["requested_by"]), executor_id=eid)
    return {"id": r["id"], "kind": r["kind"], "payload": payload, "issue_id": r["issue_id"],
            "lease_until": r["lease_until"]}


# ── 결과 보고 ─────────────────────────────────────────────────────────────

def report(eid, wid, data):
    state = data.get("state")
    result = data.get("result") or {}
    lease_sec = data.get("lease_sec")
    if not isinstance(state, str):
        raise ApiError(400, "state 가 없다")
    if not isinstance(result, dict):
        raise ApiError(400, "result 는 JSON 객체다")
    if lease_sec is not None and (isinstance(lease_sec, bool) or not isinstance(lease_sec, int)
                                  or not 0 < lease_sec <= MAX_LEASE_SEC):
        raise ApiError(400, f"lease_sec 는 1~{MAX_LEASE_SEC} 의 정수다")
    conn = _connect()
    try:
        row = work.report(conn, eid, wid, state, result, lease_sec=lease_sec)
        _pool_episode(conn, eid, row, state, result)
    except ValueError as e:
        raise ApiError(400, str(e)) from None
    except LookupError as e:
        raise ApiError(404, str(e)) from None
    except PermissionError as e:
        raise ApiError(403, str(e)) from None
    finally:
        conn.close()
    return {"ok": True, "state": row["state"]}


# ── 저장소 묶기 ───────────────────────────────────────────────────────────

def bind_repo(eid, data):
    """origin 주소로 등록 저장소를 찾아 이 실행기에 묶는다. 실행기는 저장소의 base·선언 경로를 모른다 —
    `manifest` 없이 오면 묶기만 하고 잴 자리(`base`·`manifest_path`)를 답한다(선언 칸은 건드리지 않는다).
    실행기가 그 자리로 잰 값(`repos.measure`)을 `manifest` 에 실어 다시 보내면 적고 판정 줄을 답한다."""
    origin, local_path = data.get("origin"), data.get("local_path")
    trusted, measured = data.get("trusted", False), data.get("manifest") or {}
    if not isinstance(origin, str) or not isinstance(local_path, str) or not local_path.strip():
        raise ApiError(400, "origin·local_path 는 글이다")
    if not isinstance(trusted, bool) or not isinstance(measured, dict):
        raise ApiError(400, "trusted 는 참거짓, manifest 는 JSON 객체다")
    conn = _connect()
    try:
        repo, why = repos.by_origin(conn, origin)
        if repo is None:
            raise ApiError(404, why)
        repos.bind(conn, repo["key"], eid, local_path, trusted=trusted)
        out = {"repo_key": repo["key"], "base": repo["base"], "manifest_path": repo["manifest_path"]}
        if "manifest" in data:
            out["verdict"] = repos.verdict_line(repo["key"], repos.store_probe(conn, eid, repo["key"], measured))
    finally:
        conn.close()
    config.repos_reload()
    return out



# ── 맥박(하위 설계 2 의 4.1·4.2) ─────────────────────────────────────────────

def _list_of_dicts(data, key, need=()):
    """`data[key]` 가 사전 목록인지 본다(없으면 None). 각 사전은 `need` 의 (칸, 꼴) 을 갖춰야 한다."""
    if key not in data:
        return None
    items = data[key]
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
        raise ApiError(400, f"{key} 는 JSON 객체 목록이다")
    for item in items:
        for field, check in need:
            if not check(item.get(field)):
                raise ApiError(400, f"{key} 의 {field} 가 꼴이 아니다")
    return items


def _nonempty_str(v):
    return isinstance(v, str) and bool(v)


def _offset(v):
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def _is_live(data):
    """맥박이 그 세션을 살아 있다고 보고했나 — 목록에 있으면 산 것이고, `live: false` 만 끝난 것이다
    (끝난 세션은 마지막 증분을 올리는 맥박까지 목록에 남는다, 4.2)."""
    return data.get("live") is not False


def beat(eid, data, now=None):
    """맥박 한 번. 본문을 먼저 다 재고(꼴이 틀리면 아무것도 안 쓰고 400) 그다음 적는다.

    - `executor.last_beat = now`(콘솔이 받은 시각). 첫 맥박이면 주인의 빈 기본 칸을 채운다(`_first_beat_default`, #1267 T1).
    - `journal` 의 `{work, state, result}` 를 하나씩 `work.report` — 실행기가 꺼진 동안 `uncertain` 이 된 일을 푼다.
      남의 일·없는 일·모르는 상태는 그 줄만 건너뛴다(한 줄 때문에 맥박 전체가 막히면 그 실행기가 영영
      정산을 못 한다). 콘솔에서 이미 `cancelled` 인 일은 답의 `cancel` 에 싣는다.
    - `sessions` 가 있으면 그 실행기의 `session_status` 를 덮어쓴다(빠진 sid 의 행은 지운다)·`mark_live`.
      칸이 아예 없으면 세션 행과 토큰을 건드리지 않는다. 장부 정산(발사 기록 몫이 토큰에 id8 을 묶는다)이
      `mark_live` 보다 먼저다.
    - `inbox` 는 그 sid 의 `session_status.data["inbox"]` 로, `transcripts` 는 `mirror` 로.
    - `slots`(공용 실행기의 슬롯 상태, 하위 설계 4 의 9.4)가 있으면 `executor.slots`(JSON)·`slots_at`(받은 시각)에
      덮어쓴다 — 빈 목록도 덮어쓴다(팀원 실행기). 칸이 없으면 건드리지 않는다.
    - `accounts`(공용 실행기의 계정 줄, 이슈 #1163)가 있으면 그 실행기의 `executor_account` 행을 덮어쓴다(빠진 이름은
      지운다) — 빈 목록은 「계정 없음」이라 몫을 지우고, 칸이 아예 없으면(줄을 못 지었을 때) 건드리지 않는다.
      줄은 정해진 여덟 칸만 적는다(`_account_row`) — 자격증명이 콘솔 DB 에 앉지 않게.
    - `worktrees`(그 머신의 워크트리 목록, 이슈 #1246)가 있으면 `executor.worktrees`(JSON)·`worktrees_at` 에 덮어쓴다
      (마지막 맥박이 이긴다). 칸이 없으면(옛 실행기·목록을 못 지은 맥박) 건드리지 않는다. 줄은 네 칸만, 꼴 밖 줄은
      버린다(`codeopen._clean_row`) — 한 줄 때문에 맥박 전체(장부 정산)를 400 으로 막지 않는다. `WORKTREES_MAX` 로 자른다.
    - `code_server_url`(실행기 설치가 정한 그 머신의 code-server 주소)이 꼴 안(`people.CODE_URL_RE`)이면
      `executor.code_server_url` 에 덮어쓴다 — 다시 설치해 주소가 바뀌면 다음 맥박이 따라간다. 칸이 없거나 꼴 밖이면
      건드리지 않는다. 사람 설정 `code.server_url` 은 건드리지 않는다(그것은 사람이 손으로 적는 덮어쓰기다).

    답의 `pool` 칸(`pool_reply`)이 고르기 문턱과 콘솔이 끈 계정을 실행기에 건넨다(#1163)."""
    if "proto" in data and (data["proto"] != PROTO or isinstance(data["proto"], bool)):
        raise ApiError(409, f"모르는 프로토콜: {data.get('proto')!r} — 이 콘솔은 {PROTO}")
    sessions = _list_of_dicts(data, "sessions", (("sid", _nonempty_str),))
    transcripts = _list_of_dicts(data, "transcripts", (("sid", _nonempty_str), ("offset", _offset),
                                                       ("data", lambda v: isinstance(v, str))))
    inbox = _list_of_dicts(data, "inbox", (("sid", _nonempty_str),)) or []
    journal = _list_of_dicts(data, "journal") or []
    slots = _list_of_dicts(data, "slots")
    accounts = _list_of_dicts(data, "accounts")
    worktrees = _list_of_dicts(data, "worktrees")
    code_url = data.get("code_server_url")
    at = now or tracker._now()
    conn = _connect()
    try:
        # 첫 맥박 표지 — `slots_at` 은 맥박만 쓴다(hello 는 `last_beat` 도 쓰므로 그 칸으로는 못 가른다). 데몬 맥박은 `slots`
        # 를 늘 싣는다(`executor_beat.collect`). 세션 칸을 못 모은 맥박은 `slots` 가 없어 첫 맥박으로 치지 않는다.
        first = slots is not None and conn.execute(
            "SELECT 1 FROM executor WHERE id=? AND slots_at IS NULL", (eid,)).fetchone() is not None
        conn.execute("UPDATE executor SET last_beat=? WHERE id=?", (at, eid))
        if slots is not None:
            conn.execute("UPDATE executor SET slots=?, slots_at=? WHERE id=?",
                         (json.dumps(slots, ensure_ascii=False), at, eid))
        if worktrees is not None:
            kept = [r for r in map(codeopen._clean_row, worktrees) if r is not None][:WORKTREES_MAX]
            conn.execute("UPDATE executor SET worktrees=?, worktrees_at=? WHERE id=?",
                         (json.dumps(kept, ensure_ascii=False), at, eid))
        if people.code_url_ok(code_url):
            conn.execute("UPDATE executor SET code_server_url=? WHERE id=?", (code_url, eid))
        conn.commit()
        if first:
            _first_beat_default(conn, eid)
        if accounts is not None:
            _store_accounts(conn, eid, accounts, at)
        cancel = _settle_journal(conn, eid, journal)
        if sessions is not None:
            stored = _store_sessions(conn, eid, sessions, inbox, at)
            # 걸러진 값으로 — 몸 값을 쓰면 지어낸 id8 이 남의 토큰이 아니어도 제 토큰의 10분 유예를 잘못 푼다(C1)
            sesstoken.mark_live(conn, [d["id8"] for d in stored if _is_live(d) and d["id8"]], eid)
        for t in transcripts or ():
            mirror(conn, eid, t["sid"], t["offset"], t["data"], now=at)
        pool_info = pool_reply(conn, eid)
    finally:
        conn.close()
    return {"ok": True, "cancel": cancel, "pool": pool_info}


WORKTREES_MAX = 300         # 맥박 `worktrees` 상한 — 실행기도 같은 수로 자른다(`executor_beat.WORKTREES_MAX`)


# 계정 줄에 적는 칸(맥박 `accounts` 의 한 줄, 전역 제약) — 그 밖의 키는 버린다.
ACCOUNT_KEYS = ("name", "five_hour", "seven_day", "resets", "read_at", "running", "last_pick_at", "state")
ACCOUNT_STR_MAX = 64
ACCOUNT_NUM_KEYS = ("five_hour", "seven_day", "running")   # 화면이 `int()`·`>=` 로 쓰는 칸 — 유한한 수만


def _account_resets(v):
    """`resets` 는 `pool.rows()` 가 싣는 `{"five_hour": 시각, "seven_day": 시각}` 이다 — 그 두 키의 글 값만 받는다."""
    if not isinstance(v, dict):
        return None
    return {k: v[k][:ACCOUNT_STR_MAX] for k in ("five_hour", "seven_day") if isinstance(v.get(k), str) and v[k]}


def _finite_number(v):
    """수(참거짓 아님)이고 float 로 옮겨도 유한한가 — NaN·무한·float 를 넘는 큰 정수는 거짓."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    try:
        return math.isfinite(float(v))
    except OverflowError:
        return False


def _account_row(item):
    """맥박 계정 줄 → 적을 사전. 정해진 여덟 칸만, 값은 글·수·참거짓·None 한 겹만 받는다(사전·목록은 None, 단 `resets`).
    수치 칸(`ACCOUNT_NUM_KEYS`)은 유한한 수(참거짓 아님)만 받고 나머지는 None — 고장 난 실행기 하나가 팀 화면을 막지 않게."""
    out = {}
    for key in ACCOUNT_KEYS:
        v = item.get(key)
        if key == "resets":
            v = _account_resets(v)
        elif key in ACCOUNT_NUM_KEYS:
            v = v if _finite_number(v) else None
        elif isinstance(v, str):
            v = v[:ACCOUNT_STR_MAX]
        elif not (v is None or isinstance(v, (bool, int, float))):
            v = None
        out[key] = v
    return out


def _store_accounts(conn, eid, accounts, at):
    """그 실행기의 `executor_account` 행을 맥박 하나로 덮어쓴다 — 빠진 이름은 지운다. 이름이 계정 이름 꼴이
    아닌 줄(이름이 없는 줄 포함)은 건너뛴다 — 한 줄 때문에 맥박 전체가 막히면 안 되고, 토글 경로가 이름을 경로 마디로
    쓴다. 한 맥박에 같은 이름이 둘이면 뒤가 이긴다."""
    rows = {}
    for item in accounts:
        name = item.get("name")
        if isinstance(name, str) and pool.NAME_RE.match(name):
            rows[name] = _account_row(item)
    keep = list(rows)
    gone = f" AND name NOT IN ({','.join('?' * len(keep))})" if keep else ""
    conn.execute(f"DELETE FROM executor_account WHERE executor_id=?{gone}", (eid, *keep))
    for name, d in rows.items():
        conn.execute("INSERT INTO executor_account(executor_id, name, data, received) VALUES (?, ?, ?, ?)"
                     " ON CONFLICT(executor_id, name) DO UPDATE SET data=excluded.data, received=excluded.received",
                     (eid, name, json.dumps(d, ensure_ascii=False), at))
    conn.commit()


def _settle_journal(conn, eid, journal):
    """장부 줄을 `work.report` 로 넘기고, 콘솔에서 이미 취소된 일의 번호를 돌려준다."""
    cancel = []
    for item in journal:
        wid, state, result = item.get("work"), item.get("state"), item.get("result") or {}
        if (not isinstance(wid, int) or isinstance(wid, bool) or not isinstance(state, str)
                or not isinstance(result, dict)):
            print(f"[executor_api] 맥박 장부 줄 꼴이 아니다({eid}): {item!r:.200}", file=sys.stderr, flush=True)
            continue
        try:
            row = work.report(conn, eid, wid, state, result)
        except (ValueError, LookupError, PermissionError) as e:
            print(f"[executor_api] 맥박 장부 줄 건너뜀({eid} #{wid}): {e}", file=sys.stderr, flush=True)
            continue
        _pool_episode(conn, eid, row, state, result)
        if row["state"] == "cancelled" and wid not in cancel:
            cancel.append(wid)
    return cancel


def _int(v):
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _verified_claim(conn, eid, d):
    """맥박 세션 칸의 `(id8, 이슈, 일 번호)` 가운데 콘솔 장부로 확인되는 것만(머지 전 리뷰 C1, 정본 13절 실행기 사이
    경계). 맥박이 실은 일(`work`)이 이 실행기의 세션을 띄우는 일(`TOKEN_KINDS` — 발사·이어 띄우기·배치 세션·대화
    되살림)이고 `done` 이며 그 결과의 `id8` 이 맥박의 `id8` 과 같을 때만 그 셋을 믿는다 — 이슈는 그 일의 이슈와도 같아야
    한다. 아니면 셋 다 빈 값이다. 장부 정산(`_settle_journal`)이 먼저 돌아 같은 맥박의 결과는 이미 적혀 있다 — 결과가
    다음 맥박으로 밀린 발사만 한 맥박 동안 빈 값이다. 그 id8 의 귀속 실행기(`sessowner`, 처음 보고한 실행기)도 이
    실행기여야 한다 — 남의 id8 을 제 일의 결과에 적어 보낸 실행기는 칸을 못 채운다(R2-C1). 확인 못 한 칸이 있었는지를
    넷째 값으로 낸다."""
    id8, issue, wid = d.get("id8"), _int(d.get("issue")), _int(d.get("work"))
    if not isinstance(id8, str) or not id8:
        return "", None, None, issue is not None
    r = conn.execute("SELECT kind, state, issue_id, result FROM work WHERE id=? AND executor_id=?",
                     (wid, eid)).fetchone() if wid is not None else None
    res = _loads(r["result"]) if r is not None else {}
    if (r is None or r["kind"] not in TOKEN_KINDS or r["state"] != "done" or res.get("id8") != id8
            or sessowner.owner(conn, id8) != eid):
        return "", None, None, True
    if issue is not None and issue != r["issue_id"]:
        return id8, None, wid, True
    return id8, issue, wid, False


def _store_sessions(conn, eid, sessions, inbox, at):
    """그 실행기의 세션 행을 맥박 하나로 덮어쓴다. `id8`·`issue`·`work` 는 `_verified_claim` 이 확인한 값만 칸에도
    `data` 에도 적는다 — 확인 못 한 칸은 비우고 행은 남긴다(맥박을 실패시키거나 행을 버리면 장부가 밀린 정상 세션이
    「끝남」으로 깜빡인다). 적은 세션 칸 목록을 돌려준다(`mark_live` 가 그 걸러진 id8 을 쓴다).

    sid 자체도 본다(R2-C1) — 귀속 자리(`sessowner`, sid 의 앞 여덟 자)나 이슈 세션 행이 그 세션을 다른 실행기의 것으로
    알면 그 sid 는 적지 않는다(행이 지워진 끝난 세션의 sid 를 차지하지 못하게). 거꾸로 귀속된 실행기의 맥박은 그 sid
    행을 다른 실행기가 먼저 올렸어도(보고 전 틈) 가져온다."""
    rows, mine = {}, set()
    for s in sessions:
        d = dict(s)
        other = _sid_owner_elsewhere(conn, eid, d["sid"])
        if other:
            print(f"[executor_api] 맥박 세션 건너뜀({eid}): sid {d['sid']} 는 실행기 {other} 의 세션이다",
                  file=sys.stderr, flush=True)
            continue
        if sessowner.owner(conn, sessowner.of_sid(d["sid"])) == eid:
            mine.add(d["sid"])
        id8, issue, wid, doubted = _verified_claim(conn, eid, d)
        if doubted:
            print(f"[executor_api] 맥박 세션 칸을 비웠다({eid}): sid {d['sid']} 의 id8 {d.get('id8')!r:.20}·"
                  f"이슈 {d.get('issue')!r:.12} 가 이 실행기가 보고한 일과 맞지 않는다", file=sys.stderr, flush=True)
        d.update(id8=id8, issue=issue, work=wid)
        rows[d["sid"]] = d
    for item in inbox:
        if item["sid"] in rows:
            rows[item["sid"]]["inbox"] = {k: v for k, v in item.items() if k != "sid"}
    keep = list(rows)
    marks = ",".join("?" * len(keep))
    gone = f" AND sid NOT IN ({marks})" if keep else ""
    conn.execute(f"DELETE FROM session_status WHERE executor_id=?{gone}", (eid, *keep))
    for sid, d in rows.items():
        # 남의 실행기 행은 덮어쓰지 않는다 — 그 sid 만 건너뛴다(중복 발사 가드·거울 주인이 바뀌면 안 된다). 그 sid 가
        # 이 실행기에 귀속돼 있으면 예외다 — 보고 전 틈에 다른 실행기가 먼저 올린 행을 가져온다.
        guard = "" if sid in mine else f" WHERE {_OWNED.format(t='session_status')}"
        cur = conn.execute(
            "INSERT INTO session_status(sid, id8, executor_id, issue_id, work_id, data, received)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(sid) DO UPDATE SET id8=excluded.id8, executor_id=excluded.executor_id,"
            " issue_id=excluded.issue_id, work_id=excluded.work_id, data=excluded.data, received=excluded.received"
            + guard,
            (sid, d["id8"], eid, d["issue"], d["work"], json.dumps(d, ensure_ascii=False), at))
        if cur.rowcount == 0:
            _foreign(eid, sid, "세션")
        elif d["id8"]:
            # 팀 모드 발사의 세션 행은 sessionId 없이 지어진다(`issues.record_team_launch`) — 맥박이 처음 그 세션을
            # 올릴 때 채운다(대화·결정 답 전달이 sessionId 로 세션을 찾는다). 이 실행기가 띄운 행만, 빈 칸만.
            conn.execute("UPDATE issue_session SET claude_sid=? WHERE bg_id=? AND executor_id=? AND claude_sid=''",
                         (sid, d["id8"], eid))
    conn.commit()
    return list(rows.values())


def _sid_owner_elsewhere(conn, eid, sid):
    """그 sid 의 세션이 다른 실행기의 것이면 그 실행기 id, 아니면 ''. 귀속 자리(앞 여덟 자)가 먼저고, 귀속이 아직
    없으면 이슈 세션 행(그 sessionId 나 bg id, 실행기 칸이 빈 값·`local` 이 아닌 행)이다."""
    owner = sessowner.owner(conn, sessowner.of_sid(sid))
    if owner:
        return "" if owner == eid else owner
    r = conn.execute("SELECT executor_id FROM issue_session WHERE (claude_sid=? OR bg_id=?)"
                     " AND executor_id NOT IN ('', ?, ?) ORDER BY id LIMIT 1",
                     (sid, sessowner.of_sid(sid), work.LOCAL_EXECUTOR, eid)).fetchone()
    return r[0] if r is not None else ""


# 덮어쓸 수 있는 행 — 주인이 없거나 맥박을 보낸 그 실행기다
_OWNED = "COALESCE({t}.executor_id, '') IN ('', excluded.executor_id)"


def _foreign(eid, sid, what):
    print(f"[executor_api] 맥박 {what} 건너뜀({eid}): sid {sid} 는 다른 실행기의 것", file=sys.stderr, flush=True)


def _trim(raw):
    """마지막 `MIRROR_BYTES` 만 남기고, 잘린 자리가 줄 한가운데면 다음 줄 시작까지 버린다.
    `(남긴 바이트, 앞이 줄 시작이 아님)` — 남길 자리에 줄바꿈이 없으면(한 줄이 512KB 보다 길다) 다 버리고
    뒤의 것이 줄 한가운데부터 이어지므로 참이다."""
    if len(raw) <= MIRROR_BYTES:
        return raw, False
    if raw[-MIRROR_BYTES - 1:-MIRROR_BYTES] == b"\n":
        return raw[-MIRROR_BYTES:], False
    tail = raw[-MIRROR_BYTES:]
    nl = tail.find(b"\n")
    return (tail[nl + 1:], False) if nl >= 0 else (b"", True)


def _overlap_matches(old, end, offset, raw):
    """재전송의 겹친 바이트 `[offset, min(end, offset+len(raw)))` 가 저장된 거울과 같은가. 거울에 남은
    `[end-len(old), end)` 와 겹치는 자리만 댄다(잘려 나간 앞쪽은 댈 것이 없다)."""
    start = end - len(old)
    lo, hi = max(offset, start), min(end, offset + len(raw))
    return lo >= hi or raw[lo - offset:hi - offset] == old[lo - start:hi - start]


def mirror(conn, eid, sid, offset, text, now=None):
    """세션 기록 증분 하나를 거울에 잇는다. `offset` 은 그 증분이 세션 기록 파일에서 시작하는 바이트 자리.

    - 저장된 `end_offset`(없으면 0)과 같으면 잇는다.
    - 그보다 앞이면 이미 받은 것을 다시 보낸 것이다(응답을 못 받은 실행기의 재전송) — 겹친 바이트가 저장된
      것과 같으면 겹친 앞부분은 버리고 새 뒷부분만 잇는다(다 겹치면 그대로). 다르면 파일이 바뀐 것이라
      아래처럼 gap 으로 다시 시작한다.
    - 그보다 뒤면(가운데가 빠졌다) `gap=1` 로 놓고 그 증분부터 다시 시작한다.
    남는 것은 마지막 512KB 이고 첫 글자는 줄의 시작이다 — 한 줄이 512KB 보다 길어 그럴 수 없으면 `gap=1`.
    다른 실행기의 sid(거울 행이나, 아직 거울이 없으면 세션 행의 주인이 다르다, 또는 귀속 자리가 다른 실행기다 —
    `_sid_owner_elsewhere`)는 건드리지 않는다."""
    at = now or tracker._now()
    raw = text.encode("utf-8")
    row = conn.execute("SELECT executor_id, end_offset, data, gap FROM transcript_mirror WHERE sid=?",
                       (sid,)).fetchone()
    owner = row["executor_id"] if row is not None else None
    if row is None:
        sess = conn.execute("SELECT executor_id FROM session_status WHERE sid=?", (sid,)).fetchone()
        owner = sess["executor_id"] if sess is not None else None
    if (owner and owner != eid) or _sid_owner_elsewhere(conn, eid, sid):
        _foreign(eid, sid, "세션 기록")
        return
    end = (row["end_offset"] or 0) if row is not None else 0
    old = ((row["data"] or "") if row is not None else "").encode("utf-8")
    gap = (row["gap"] or 0) if row is not None else 0
    if offset == end:
        data, new_end = old + raw, end + len(raw)
    elif offset < end and row is not None and _overlap_matches(old, end, offset, raw):
        if offset + len(raw) <= end:
            return
        data, new_end = old + raw[end - offset:], offset + len(raw)
    else:
        data, new_end, gap = raw, offset + len(raw), 1
    try:
        kept, partial = _trim(data)
        body = kept.decode("utf-8")
    except UnicodeDecodeError:                  # 겹침 자리가 글자 한가운데 — 이을 수 없다
        kept, partial = _trim(raw)
        body, new_end, gap = kept.decode("utf-8", "replace"), offset + len(raw), 1
    if partial:
        gap = 1
    cur = conn.execute(
        "INSERT INTO transcript_mirror(sid, executor_id, end_offset, data, gap, updated)"
        " VALUES (?, ?, ?, ?, ?, ?)"
        " ON CONFLICT(sid) DO UPDATE SET executor_id=excluded.executor_id, end_offset=excluded.end_offset,"
        " data=excluded.data, gap=excluded.gap, updated=excluded.updated"
        f" WHERE {_OWNED.format(t='transcript_mirror')}", (sid, eid, new_end, body, gap, at))
    if cur.rowcount == 0:
        _foreign(eid, sid, "세션 기록")
    conn.commit()


# ── 꺼짐 판정(하위 설계 2 의 10절) ──────────────────────────────────────────

def _secs(a, b):
    """`_now()` 꼴 두 시각 사이 초(b - a)."""
    return (datetime.datetime.fromisoformat(b) - datetime.datetime.fromisoformat(a)).total_seconds()


def state_of(row, now):
    """`"online"`·`"suspect"`·`"offline"`. `row` 는 실행기 행(`last_beat`·`bye_at`), `now` 는 `_now()` 꼴 글.

    마지막 맥박이 45초 안이면 online, 3분 안이면 suspect, 그 넘어 또는 맥박이 없으면 offline. `bye` 를 마지막
    맥박과 같은 초거나 그 뒤에 받았으면 바로 offline 이다 — 끝내는 데몬은 마지막 맥박과 bye 를 한 초 안에 보낼
    수 있고, 다시 뜬 데몬은 `hello` 가 `bye_at` 을 지운다."""
    last, bye_at = row["last_beat"] or "", row["bye_at"] or ""
    if not last:
        return "offline"
    if bye_at and bye_at >= last:
        return "offline"
    age = _secs(last, now)
    if age <= ONLINE_SEC:
        return "online"
    return "suspect" if age <= OFFLINE_SEC else "offline"


def _minus(at, sec):
    return (datetime.datetime.fromisoformat(at)
            - datetime.timedelta(seconds=sec)).isoformat(timespec="seconds")


def _offline_counts(conn, eid, last_beat):
    """(살아 있던 세션 수, 대기 일 수, 확인 불가 일 수). 확인 불가는 내줬는데 결과가 없는 일(`leased`·`started`·
    `uncertain`)이다 — 배치 일(plugin_job·command)은 결과가 와야 기록 몫이 배치 이력에 적으므로, 실행기가 꺼진
    채면 배치 화면에 「queued #N」 만 남는다. 꺼짐 알림이 그 수를 사람에게 알린다(Task 11 이 정한 자리).

    셀 것은 **이번 꺼짐에 걸린 일**뿐이다 — 마지막 맥박(`last_beat`) 때 임대가 살아 있던 일(`lease_until >=
    last_beat`). 끝내 풀리지 않은 묵은 `uncertain` 까지 세면 그런 일 하나가 꺼질 때마다 알림을 다시 낸다. 두 시각은
    모두 콘솔 `_now()` 꼴이라 사전순이 곧 시각순이다."""
    live = sum(1 for (d,) in conn.execute("SELECT data FROM session_status WHERE executor_id=?", (eid,))
               if _is_live(_loads(d)))
    (queued,) = conn.execute("SELECT COUNT(*) FROM work WHERE executor_id=? AND state='queued'",
                             (eid,)).fetchone()
    (unsure,) = conn.execute("SELECT COUNT(*) FROM work WHERE executor_id=?"
                             " AND state IN ('leased','started','uncertain') AND lease_until>=?",
                             (eid, last_beat)).fetchone()
    return live, queued, unsure


def _loads(text):
    try:
        val = json.loads(text or "{}")
    except (TypeError, ValueError):
        return {}
    return val if isinstance(val, dict) else {}


def _offline_recipients(conn, ex):
    """주인 한 명, 공용 실행기(`unattended=1`)면 꺼지지 않은 관리자 전원."""
    if ex["unattended"]:
        return [r["id"] for r in people.list_people(conn, include_disabled=False) if people.is_admin(r)]
    return [ex["user_id"]]


def _notify_offline(conn, ex, live, queued, unsure, now):
    import notify
    last = ex["last_beat"]
    name = ex["name"] or ex["id"]
    notify.emit("watch_fail", f"실행기 꺼짐: {name} ({ex['id']})",
                body=f"마지막 맥박 {last[11:16]} · 살아 있던 세션 {live} · 대기 일 {queued}"
                     + (f" · 확인 불가 일 {unsure}(결과는 다시 붙으면 장부로 온다)" if unsure else "") + "."
                     " 세션은 그 머신에서 계속 돌 수 있다 — 다시 붙으면 맥박이 실제 상태로 덮는다.",
                prio=4, dedup=f"executor-offline:{ex['id']}:{last}",
                now=now, conn=conn, to=_offline_recipients(conn, ex))


def sweep(conn, now=None):
    """1분 검사. 알린 실행기 id 목록을 돌려준다.

    ① 꺼짐 알림: 폐기되지 않은 원격 실행기 가운데 `offline` 이고, 그 꺼짐(`last_beat`)을 아직 알리지 않았고
       (`offline_noted != last_beat`), 살아 있던 세션이나 대기 일·이번 꺼짐에 걸린 확인 불가 일이 있으면 주인(공용 실행기면 관리자)에게
       한 번.
       다시 맥박이 오면 `last_beat` 가 바뀌어 다음 꺼짐을 또 한 번 알린다. 세션 행은 지우지 않는다(「상태 모름」).
    ② `queued` 로 30분 넘은 `chat` 은 `cancelled`(결과 `{"reason":"undelivered"}`). 다른 종류는 기한 없이 기다린다.
    ③ 임대가 지난 원격 일은 `work.expire` 로 `uncertain`. 내장 실행기(`local`) 몫은 그 락 쥔 쪽이 정리한다.
    ④ 끝난 지 7일 지난 팀 머지 큐 제출의 bundle 을 지운다(`merge_bundles.prune`).
    ⑤ 팀 모드 — approved 로 남은 개인 큐 요청(보류로 돌아왔거나 넣다 만 것)을 그 실행기의 `merge_local` 일로 다시
       넣는다(`merge_worker.enqueue_team_local`, preflight F10).
    ⑥ 팀 모드 — 산 세션에 막혀 보류된 개인 큐 수리를, 막던 것이 끝났으면 그 요청 실행기로 한 번 다시 띄운다
       (`merge_worker.sweep_held_repairs`, 이슈 #959).
    ⑦⑧ 팀 모드 — 오래 안 나간 예약 게이트의 착지 예약 풀기와 주기 제출(`_team_submit_steps`, #1161 Task 13).
    ⑨ 팀 모드 — 꺼진 머지 실행기를 기다리는 팀 일이 있으면 관리자에게 꺼짐 한 번에 한 번(`_merge_executor_waits`)."""
    at = now or tracker._now()
    noted = []
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM executor WHERE id<>? AND revoked_at='' ORDER BY rowid", (work.LOCAL_EXECUTOR,))]
    for ex in rows:
        if state_of(ex, at) != "offline" or not ex["last_beat"] or ex["offline_noted"] == ex["last_beat"]:
            continue
        live, queued, unsure = _offline_counts(conn, ex["id"], ex["last_beat"])
        if not live and not queued and not unsure:
            continue
        cur = conn.execute("UPDATE executor SET offline_noted=? WHERE id=? AND last_beat=?",
                           (ex["last_beat"], ex["id"], ex["last_beat"]))
        conn.commit()
        if cur.rowcount != 1:                   # 그 사이 맥박이 왔다 — 꺼짐이 아니다
            continue
        _notify_offline(conn, ex, live, queued, unsure, at)
        noted.append(ex["id"])
    conn.execute("UPDATE work SET state='cancelled', result=?, updated=?"
                 " WHERE kind='chat' AND state='queued' AND created<?",
                 (json.dumps({"reason": "undelivered"}), at, _minus(at, CHAT_TTL_SEC)))
    conn.commit()
    for (eid,) in conn.execute("SELECT DISTINCT executor_id FROM work WHERE executor_id<>?"
                               " AND state IN ('leased','started')", (work.LOCAL_EXECUTOR,)).fetchall():
        work.expire(conn, executor_id=eid, now=at)
    merge_bundles.prune(conn, now=at)
    if config.is_team():
        import merge_worker      # 지연 import — 1분 검사만 쓴다
        merge_worker.enqueue_team_local(conn, now=at)
        try:
            merge_worker.sweep_held_repairs(conn)
        except Exception as e:                                  # noqa: BLE001 — 앞 단계 결과를 잃지 않는다
            print(f"[executor_api] 보류된 수리 재집기 실패: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        _team_submit_steps(conn, at)
        try:
            _merge_executor_waits(conn, at)
        except Exception as e:                                  # noqa: BLE001 — 앞 단계 결과를 잃지 않는다
            print(f"[executor_api] 꺼진 머지 실행기 검사 실패: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
    return noted


# 꺼진 머지 실행기 알림을 낸 꺼짐 — 뒤에 실행기 id, 값은 그때의 `last_beat`(내부 표시, 사람 설정이 아니다).
MERGE_OFFLINE_NOTED_PREFIX = "team_merge.offline_noted."


def _merge_executor_waits(conn, at):
    """⑨ 머지 실행기가 꺼짐(`state_of` 의 `offline`, ① 과 같은 판정)이고 그 실행기를 기다리는 팀 일
    (`team_queue.merge_executor_waiting`)이 있으면 관리자에게 `merge_executor_offline_waiting` 한 건. 꺼짐 하나에 한 번이다
    — (실행기 id, 그 `last_beat`)를 설정 `MERGE_OFFLINE_NOTED_PREFIX<id>` 에 적어 같은 꺼짐은 다시 알리지 않고, 맥박이
    다시 왔다 또 꺼지면(`last_beat` 가 바뀜) 또 알린다. 기다리는 일이 없으면 적지 않는다 — 꺼진 채 일이 생기면 그때
    알린다. ① 이 같은 꺼짐을 이미 관리자에게 알린 공용 실행기(`offline_noted == last_beat`)는 건너뛴다 — 팀원 PC 인
    머지 실행기의 ① 은 주인에게 가므로 그때는 관리자에게 따로 낸다."""
    import team_queue        # 지연 import — 1분 검사(팀 모드)만 쓴다
    seen = set()
    for r in repos.rows(conn, enabled_only=True):
        eid = team_queue.merge_executor_of(conn, r)
        if not eid or eid == work.LOCAL_EXECUTOR or eid in seen:
            continue
        seen.add(eid)
        ex = conn.execute("SELECT * FROM executor WHERE id=? AND revoked_at=''", (eid,)).fetchone()
        if ex is None or not ex["last_beat"] or state_of(ex, at) != "offline":
            continue
        if ex["unattended"] and ex["offline_noted"] == ex["last_beat"]:
            continue        # ① 이 이 꺼짐을 이미 관리자에게 알렸다(공용 실행기) — 같은 꺼짐을 두 번 알리지 않는다
        key = MERGE_OFFLINE_NOTED_PREFIX + eid
        if tracker.setting_get(conn, key, "") == ex["last_beat"]:
            continue
        waiting = team_queue.merge_executor_waiting(conn, eid)
        if not waiting:
            continue
        tracker.setting_set(conn, key, ex["last_beat"])
        team_queue._notify(conn, "merge_executor_offline_waiting", None, repo=", ".join(waiting),
                           text=f"머지 실행기 {ex['name'] or eid}({eid}) 의 마지막 맥박 {ex['last_beat'][11:16]} — 이 저장소의"
                                " 준비·착지·머지 뒤 작업이 그 실행기를 기다린다")


def _team_submit_steps(conn, at):
    """1분 검사의 팀 머지 큐 몫 — ⑦ 쥔 예약의 게이트가 오래 안 나갔으면 예약 풀기(`team_queue.release_stale_reservations`)
    ⑧ 시각이 된 주기 제출 넣기(`team_queue.due_submits` → `trigger_submit(…, "schedule")`). 한 단계·한 실행기의 실패가
    다른 것을 막지 않는다."""
    import team_queue        # 지연 import — 1분 검사(팀 모드)만 쓴다
    try:
        team_queue.release_stale_reservations(conn, now=at)
    except Exception as e:                                      # noqa: BLE001
        print(f"[executor_api] 착지 예약 풀기 실패: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
    try:
        due = team_queue.due_submits(conn, at)
    except Exception as e:                                      # noqa: BLE001
        print(f"[executor_api] 주기 제출 고르기 실패: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        due = []
    for eid, repo in due:
        try:
            team_queue.trigger_submit(conn, eid, repo, "schedule")
        except Exception as e:                                  # noqa: BLE001
            print(f"[executor_api] 주기 제출을 못 넣었다({eid}, {repo}): {type(e).__name__}: {e}",
                  file=sys.stderr, flush=True)


def _sweep_loop(*, wait=time.sleep, first_delay=OFFLINE_SEC, interval=SWEEP_SEC):
    """`sweep` 를 `interval` 마다 돈다. 첫 검사는 `first_delay` 뒤 — 콘솔이 막 다시 떴을 때는 모든 실행기의
    `last_beat` 가 콘솔이 꺼져 있던 동안만큼 묵어 있다. 산 실행기가 다시 붙을 때(재시도 상한 60초)까지 기다리지
    않으면 콘솔 재기동마다 헛 꺼짐 알림이 나간다. 한 번의 실패는 다음 회차를 막지 않는다."""
    delay = first_delay
    while True:
        wait(delay)
        delay = interval
        try:
            conn = _connect()
            try:
                sweep(conn)
            finally:
                conn.close()
        except Exception:                                       # noqa: BLE001 — 검사 스레드는 죽지 않는다
            traceback.print_exc()


def start_sweeper():
    """1분 검사 데몬 스레드를 띄운다(팀 모드 콘솔만 부른다, 열린 결정 7)."""
    th = threading.Thread(target=_sweep_loop, name="executor-sweep", daemon=True)
    th.start()
    return th


# ── 일 취소(3.4 「확인 불가 풀기」·3.8 대기 취소) ────────────────────────────

_CANCEL_RE = re.compile(r"^/api/work/(\d+)/cancel$")


def owns_cancel(path):
    return bool(_CANCEL_RE.match(path))


# 머지 계열 일곱(`work.MERGE_KINDS`)을 일반 취소가 받지 않을 때 가리키는 길 — 그 일의 상태 기계를 아는 손잡이.
_MERGE_CANCEL_ROUTE = {
    "merge_local": "/merge 의 요청 취소나 /merge/work/<일>/uncertain-clear",
    "submit": "/merge/work/<일>/uncertain-clear",
    "submit_after": "/merge/work/<일>/uncertain-clear",
    "merge_prepare": "/merge/submissions/<n>/cancel 이나 /merge/team/uncertain-clear/<일>",
    "gate": "/merge/submissions/<n>/cancel 이나 /merge/submissions/<n>/uncertain-clear",
    "merge_land": "/merge/team/uncertain-clear/<일>",
    "merge_after": "/merge 의 팀 큐 손잡이",
}


def cancel_request(path, principal):
    """`POST /api/work/<id>/cancel` — `(HTTP 코드, 응답 사전)`. 시킨 사람(`requested_by`)이나 관리자만,
    `queued`·`uncertain` 인 일만 `cancelled` 로 돌린다. 실행기·서비스 토큰은 사람이 아니라 못 한다.

    머지 계열 일곱(`work.MERGE_KINDS`)은 409 로 받지 않는다 — 이 길은 일 행만 바꾸고 제출·요청·예약은 모른다. 예약을
    쥔 제출의 줄 선 게이트를 여기서 거두면 예약이 안 풀려 그 저장소 착지가 모두 서고, 확인 불가 `merge_land`·
    `merge_local` 을 여기서 풀면 그 풀기의 처리(제출 `failed`, 요청 `failed`)를 건너뛴다. 그 일들은 `/merge` 의
    풀기·취소(`team_queue.cancel`·`clear_uncertain`)가 맡는다."""
    m = _CANCEL_RE.match(path)
    if m is None:
        return 404, {"error": f"없는 끝점: {path}"}
    wid = int(m.group(1))
    uid = getattr(principal, "user_id", None)
    if uid is None or getattr(principal, "via", "") in ("executor", "service"):
        return 403, {"error": "사람만 일을 취소할 수 있다"}
    conn = _connect()
    try:
        row = conn.execute("SELECT state, requested_by, kind FROM work WHERE id=?", (wid,)).fetchone()
        if row is None:
            return 404, {"error": f"없는 일: {wid}"}
        # 남의 일 취소는 실행기 전반을 다루는 관리자 동작(`executor.any`)이다.
        if row["requested_by"] != str(uid) and not people.can(principal, "executor.any"):
            return 403, {"error": "시킨 사람이나 관리자만 취소할 수 있다"}
        if row["kind"] in work.MERGE_KINDS:
            return 409, {"error": f"머지 큐 일({row['kind']})은 여기서 취소하지 않는다 —"
                                  f" {_MERGE_CANCEL_ROUTE.get(row['kind'], '/merge')} 로"}
        if not work.cancel(conn, wid, by=str(uid)):
            state = conn.execute("SELECT state FROM work WHERE id=?", (wid,)).fetchone()["state"]
            return 409, {"error": f"대기 중이거나 확인 불가인 일만 취소한다(지금 {state})"}
    finally:
        conn.close()
    return 200, {"ok": True, "state": "cancelled"}
