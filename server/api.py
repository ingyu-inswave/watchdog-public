"""이슈 API(이슈 #2294 판 B 2.3) — `/api/v1/` 의 JSON 끝점과 쓰기 한 번의 틀.

판 C 는 2.3 「서버 API 계약」만 보고 동기화를 짓는다 — 응답 칸은 `tests/test_server_api_contract.py` 가 계약에서 손으로
옮긴 기대값과 1:1 로 잰다. 리포트·첨부의 날 본문 끝점은 `server/blobs.py` 에 있고 이 모듈의 틀(인증·`op_id`·트랜잭션)을
같이 쓴다.

**요청 한 번의 차례**(3.3). 토큰으로 사람을 가린다(없으면 401 `no_token`, 모르거나 폐기됐거나 주인이 꺼졌으면 401
`bad_token`, 둘 다 `WWW-Authenticate: Bearer`) → 토큰 행에 판 머리(`X-Watchdog-Version`)를 적는다 → 세대 머리
(`X-Watchdog-Epoch`)가 지금 세대와 다르면 410 `epoch_changed` → 끝점. 쓰기는 거기서 `tx` 를 열고 → `op_seen` 을 본다 →
`tracker.set_src` 로 출처를 심는다 → `tracker` 함수로 쓴다 → 일지(`server/journal.py`)와 이슈의 `sync_seq` → `op_seen`
에 응답을 적는다 → 커밋. 판 비교로 거절하는 426 `upgrade_required` 는 판 D 의 판 문(`server/version_gate.py`)이 가르고
`endpoint` 가 인증 뒤·세대 검사 앞에 건다 — `me` 는 판 문 밖이라 폭 밖 콘솔도 `me.version` 으로 제 처지를 본다.

**같은 쓰기 두 번.** (사람, `op_id`) 마다 처음 성공 응답을 30일 둔다. 같은 경로·같은 본문(sha256)이면 그 응답에
`"replayed": true` 를 더하고 `epoch` 를 지금 세대로 바꿔 돌려주고 아무것도 다시 쓰지 않는다. 다르면 409
`op_conflict`. 실패 응답(4xx)은 트랜잭션째 버려져 남지 않는다 — 다시 보내면 다시 잰다(아무것도 안 썼으므로 두 번 쓰일
것이 없다). 바뀐 것이 없는 성공(같은 값 고치기, 이미 있는 커밋)은 그 응답만 따로 적는다.

**인증 없는 끝점.** `health` 와 `POST /install-code`(이슈 #20572) 둘뿐이다. 설치 코드 끝점은 `endpoint()` 를 지나지 않아 판 문·세대
검사·`touch` 가 없고, 답에 공통 칸(`epoch`·`seq`)을 싣지 않는다(`post_install_code`). `me` 는 `install`(팀원이 받을 판)을 싣고,
`changes` 는 성공한 길에서만 설치 코드가 이은 토큰의 `joined_at` 을 적는다(`server/install_srv.py`).

**일지에 없는 변경은 없다.** 끝점이 일지 행을 하나도 안 쓰면 `tracker` 함수가 건드린 것(`updated` 시각 등)까지 되돌린다.

**출처.** 콘솔이 보낸 `src.kind` 를 믿는다(조정자 판단 F4) — `tracker.create`·`update` 의 맡는 방식 문턱이 콘솔에서와
같이 돈다. `sync` 는 문턱이 열린 출처라(`tracker.OWNER_GATE_OPEN`) `owner='claude'` 가 그대로 남는다. `src` 가 없으면
`direct`(문턱이 닫힌 출처)다."""
import dataclasses
import datetime as _dt
import hashlib
import json
import re
import sqlite3

import claude_run
import tracker

from server import app, asks, conntoken, db, install_srv, journal, settings, version_gate
from server.app import ApiError, json_response

API = "/api/v1"
OP_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
AT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$")
OP_KEEP_DAYS = 30
JSON_MAX = app.DEFAULT_MAX_BYTES                 # 쓰기 JSON 본문 상한 1 MiB(2.3)
JSON_CTYPE = "application/json"
CHANGES_LIMIT_DEFAULT = 200
CHANGES_LIMIT_MAX = 1000
VERSION_LAG_KEY = "team.version_lag"          # 판 D 3.2 의 허용 폭 — 값 검사와 기본값은 `server/settings.py` 의 표
WWW_AUTH = (("WWW-Authenticate", "Bearer"),)
REPO_TAG = "repo:"
# 「저장소 없음」 표지(콘솔 `repos.NO_REPO`, 이슈 #20179) — 저장소 키가 아니다. 서버는 콘솔 모듈을 import 하지 않아 글자로 둔다.
NO_REPO = "none"

# 만들기·고치기가 받는 이슈 칸(2.3 「행의 칸」) — 나머지는 서버가 채운다.
ISSUE_FIELDS = ("title", "body", "state", "prio", "kind", "size", "tags", "due", "end_kind", "owner",
                "launch_model", "launch_effort", "parent_id", "assignee")
# `tracker.create` 가 받는 칸 — 나머지(`end_kind`·`launch_*`·`assignee`)는 같은 tx 의 `tracker.update`, 부모는
# `tracker.set_parent` 로 쓴다(3.3).
_CREATE_ARGS = ("body", "state", "prio", "kind", "size", "tags", "due", "owner")
_STR_FIELDS = ("title", "body", "state", "prio", "kind", "tags", "end_kind", "owner", "launch_model",
               "launch_effort", "assignee")
DECISION_SET_STATES = ("expired", "dropped", "carried")
INT_MAX = 2 ** 63                     # 번호·정수 칸이 받는 범위 0 ≤ v < 2**63(sqlite INTEGER) — 밖은 400


def _domains():
    """값 검사가 받는 목록 — 422 `rejected` 의 `domains`. 일반 대화(`CHAT_KIND`)는 개인 콘솔의 것이라 받지 않는다."""
    return {"state": list(tracker.STATES), "prio": list(tracker.PRIOS),
            "kind": [k for k in tracker.KINDS if k != tracker.CHAT_KIND],
            "size": list(tracker.SIZES), "owner": list(tracker.OWNERS), "end_kind": [""] + list(tracker.END_KINDS),
            "launch_model": [""] + list(claude_run.MODELS), "launch_effort": [""] + list(claude_run.EFFORT_LEVELS),
            "step": [""] + list(tracker.STEPS), "decision_state": list(DECISION_SET_STATES)}


# ── 오류 ──────────────────────────────────────────────────────────────

def bad_request(message, fields=()):
    return ApiError(400, "bad_request", message, fields=list(fields))


def rejected(message, *keys):
    doms = _domains()
    return ApiError(422, "rejected", message, domains={k: doms[k] for k in keys if k in doms} if keys else doms)


def not_found(what):
    return ApiError(404, "not_found", f"없는 {what}다")


def upgrade_required(conn, console_header):
    """426 `upgrade_required` — 판 문의 거절 본문(2.3 오류 표의 평평한 칸)을 오류로. 받을지는 묻지 않는다."""
    return _upgrade_error(version_gate.refusal(console_header or "", app.version_pair(), version_lag(conn)))


def _upgrade_error(body):
    body = dict(body)
    return ApiError(426, body.pop("error"), body.pop("message"), **body)


# ── 판 ────────────────────────────────────────────────────────────────

def version_lag(conn):
    """팀 설정 `team.version_lag`(0~20) — 없거나 틀리면 표의 기본값(2)."""
    return settings.get(conn, VERSION_LAG_KEY)


def parse_console_version(header):
    """`<호환>.<발행>` → 호환 정수, 꼴이 아니면 None."""
    pair = version_gate.parse(header)
    return pair[0] if pair else None


def version_info(conn, console_header):
    """`me.version` — `{"server", "min", "console", "ok"}`(판 D 2.5 의 묶음 꼴). `min` = Sk − L."""
    minimum = version_gate.minimum(app.version_pair(), version_lag(conn))
    ck = parse_console_version(console_header)
    return {"server": app.version(), "min": minimum, "console": console_header or "",
            "ok": ck is not None and ck >= minimum}


# ── 요청 틀 ───────────────────────────────────────────────────────────

@dataclasses.dataclass
class Caller:
    user_id: int
    login: str
    name: str
    token_id: int
    token_label: str
    token_created: str
    version: str
    kind: str = "person"          # `person` 이거나 `machine`(기계 토큰, 이슈 #20223 판 3)
    repo: str = ""                # 기계 토큰이 묶인 저장소 키(사람은 빈 값) — 실행기 끝점이 잰다(`tjobs._own_repo`)
    scope: str = ""               # 사람 토큰의 갈래 — 빈 값은 연결 토큰, `ask` 는 요청 토큰(이슈 #20494)


@dataclasses.dataclass
class Ctx:
    conn: object
    req: object
    who: Caller

    def body(self, limit):
        """날 본문 — `Content-Length` 가 `limit` 을 넘으면 읽기 전에 413 `too_large`."""
        try:
            n = int(self.req.headers.get("Content-Length") or 0)
        except ValueError:
            raise bad_request("Content-Length 가 정수가 아니다") from None
        if n < 0:
            raise bad_request("Content-Length 가 음수다")
        if n > limit:
            raise ApiError(413, "too_large", f"본문이 상한({limit}B)을 넘는다", limit=limit)
        return self.req.body()

    def ctype(self):
        return (self.req.headers.get("Content-Type") or "").split(";")[0].strip().lower()

    def json(self, allowed, required=("op_id",)):
        """JSON 쓰기 본문 → (날 바이트, 사전). 꼴·모르는 칸·빠진 칸은 400, `Content-Type` 이 JSON 이 아니면 415."""
        if self.ctype() != JSON_CTYPE:
            raise ApiError(415, "bad_type", f"본문은 {JSON_CTYPE} 이어야 한다")
        raw = self.body(JSON_MAX)
        try:
            obj = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise bad_request("JSON 이 아니다") from None
        if not isinstance(obj, dict):
            raise bad_request("본문은 JSON 객체여야 한다")
        unknown = sorted(set(obj) - set(allowed))
        if unknown:
            raise bad_request("모르는 칸이 있다", unknown)
        missing = [k for k in required if k not in obj]
        if missing:
            raise bad_request("빠진 칸이 있다", missing)
        return raw, obj


def authenticate(conn, req):
    raw = (req.headers.get("Authorization") or "").strip()
    scheme, _, token = raw.partition(" ")
    token = token.strip()
    if not raw or scheme.lower() != "bearer" or not token:
        raise ApiError(401, "no_token", "연결 토큰이 없다 — Authorization: Bearer <토큰>", headers=WWW_AUTH)
    row = conntoken.lookup(conn, token, machine=True)
    if row is None:
        raise ApiError(401, "bad_token", "모르는 토큰이거나 폐기됐거나 주인이 꺼졌다", headers=WWW_AUTH)
    version = (req.headers.get("X-Watchdog-Version") or "").strip()
    conntoken.touch(conn, row["id"], version)
    extra = conn.execute("SELECT t.created, u.name FROM conn_token t JOIN user u ON u.id=t.user_id WHERE t.id=?",
                         (row["id"],)).fetchone()
    return Caller(row["user_id"], row["login"], extra["name"] if extra else "", row["id"], row["label"],
                  extra["created"] if extra else "", version, row["kind"], row.get("repo", ""), row.get("scope", ""))


def check_kind(who, allowed):
    """기계 토큰은 실행기 끝점(`allowed="machine"`)만, 사람 토큰은 그 밖의 끝점만 쓴다 — 아니면 403. 요청 토큰(`who.scope`
    가 `ask`, 이슈 #20494)은 `allowed="ask"` 인 팀원 요청 끝점만 쓰고 그 밖의 사람 끝점은 403 `ask_only` 다. `"ask"` 끝점은
    사람의 두 토큰(연결·요청)을 다 받고 기계 토큰은 받지 않는다."""
    if who.kind == conntoken.MACHINE and allowed != conntoken.MACHINE:
        raise ApiError(403, "machine_not_allowed", "기계 토큰은 팀 주기 작업의 실행기 끝점만 쓴다")
    if who.kind != conntoken.MACHINE and allowed == conntoken.MACHINE:
        raise ApiError(403, "machine_only", "이 끝점은 작업 실행기의 기계 토큰만 쓴다")
    if who.scope == conntoken.ASK and allowed == "person":
        raise ApiError(403, "ask_only", "요청 토큰은 팀원 요청 끝점만 쓴다")


def check_epoch(conn, req):
    want = (req.headers.get("X-Watchdog-Epoch") or "").strip()
    if want:
        cur = db.epoch(conn)
        if want != cur:
            raise ApiError(410, "epoch_changed", "서버 세대가 바뀌었다 — 보내기를 멈추고 after=0 으로 다시 받아라",
                           epoch=cur)


def ok(code, obj, conn, seq=None):
    """성공 응답 — 공통 칸 `epoch`·`seq` 를 붙인다(이미 있으면 그대로)."""
    out = dict(obj)
    out.setdefault("epoch", db.epoch(conn))
    out.setdefault("seq", seq)
    return json_response(code, out)


# ── 쓰기 한 번 ────────────────────────────────────────────────────────

class _NoChange(Exception):
    def __init__(self, code, obj):
        super().__init__("바뀐 것 없음")
        self.code, self.obj = code, obj


class _Seen(Exception):
    def __init__(self, resp):
        super().__init__("이미 받은 op_id")
        self.resp = resp


def op_id_of(value):
    if not isinstance(value, str) or not OP_ID_RE.match(value):
        raise bad_request("op_id 는 1~64자의 [A-Za-z0-9_-] 다", ["op_id"])
    return value


def src_of(value):
    """`src` 칸 → (kind, detail). 없으면 ("direct", "")."""
    if value is None:
        return "direct", ""
    if not isinstance(value, dict) or set(value) - {"kind", "detail"}:
        raise bad_request("src 는 {\"kind\", \"detail\"} 이다", ["src"])
    kind, detail = value.get("kind", ""), value.get("detail", "")
    if kind not in tracker.SRC_KINDS or not isinstance(detail, str):
        raise bad_request(f"src.kind 는 {'·'.join(tracker.SRC_KINDS)} 가운데 하나다", ["src"])
    return kind, detail


def _cutoff():
    return (_dt.datetime.now() - _dt.timedelta(days=OP_KEEP_DAYS)).strftime("%Y-%m-%dT%H:%M:%S")


def _seen(conn, who, op_id, route, sha):
    row = conn.execute("SELECT route, body_sha, code, response FROM op_seen WHERE user_id=? AND op_id=?",
                       (who.user_id, op_id)).fetchone()
    if row is None:
        return None
    if row["route"] != route or row["body_sha"] != sha:
        return ApiError(409, "op_conflict", "같은 op_id 로 다른 쓰기를 보냈다").response()
    body = json.loads(row["response"])
    body["epoch"] = db.epoch(conn)            # 공통 칸은 지금 세대(2.3) — 적어 둔 옛 세대가 아니다
    body["replayed"] = True
    return json_response(row["code"], body)


def _record(conn, who, op_id, route, sha, code, obj):
    conn.execute("INSERT INTO op_seen(user_id, op_id, route, body_sha, code, response, at) VALUES (?,?,?,?,?,?,?)",
                 (who.user_id, op_id, route, sha, code, json.dumps(obj, ensure_ascii=False), tracker._now()))


def run_write(ctx, op_id, body_key, src, work):
    """쓰기 한 번(3.3). `work(j, cleanup)` 는 `tx` 안에서 `tracker` 로 쓰고 일지 `j` 에 행을 더한 뒤 `(코드, 사전)` 을
    낸다. `cleanup` 목록에 넣은 함수는 트랜잭션을 버리면 되돌리기 전, 쓰기 잠금을 쥔 채 불린다(디스크에 쓴 리포트·첨부
    파일을 지운다 — `db.tx` 의 `on_abort`)."""
    conn, who = ctx.conn, ctx.who
    route = f"{ctx.req.method} {ctx.req.path}"
    sha = hashlib.sha256(body_key).hexdigest()
    kind, detail = src
    cleanup = []
    try:
        with db.tx(conn, on_abort=cleanup):
            hit = _seen(conn, who, op_id, route, sha)
            if hit is not None:
                raise _Seen(hit)
            conn.execute("DELETE FROM op_seen WHERE at < ?", (_cutoff(),))
            j = journal.Journal(conn, user_id=who.user_id, login=who.login, via=kind)
            tracker.set_src(kind, detail, session="")
            try:
                code, obj = work(j, cleanup)
            finally:
                tracker.clear_src()
            out = {**obj, "epoch": db.epoch(conn), "seq": obj.get("seq", j.last) if j.seqs else None}
            if not j.seqs:
                raise _NoChange(code, out)
            _record(conn, who, op_id, route, sha, code, out)
    except _Seen as s:
        return s.resp
    except _NoChange as n:
        # 바뀐 것이 없다 — tracker 가 건드린 것까지 버렸다. 응답만 따로 적어 다시 보내기가 같은 답을 받게 한다.
        with db.tx(conn):
            hit = _seen(conn, who, op_id, route, sha)
            if hit is not None:
                return hit
            _record(conn, who, op_id, route, sha, n.code, n.obj)
        return json_response(n.code, n.obj)
    return json_response(code, out)


# ── 칸 검사 ───────────────────────────────────────────────────────────

def at_of(value, key="at"):
    if value is None:
        return None
    if not isinstance(value, str) or not AT_RE.match(value):
        raise bad_request(f"{key} 는 YYYY-MM-DDTHH:MM:SS 꼴이다", [key])
    return value


def in_range(value):
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value < INT_MAX


def int_of(value, key, *, none=False):
    """정수 칸 — 0 ≤ v < 2**63 밖이면 400(sqlite 에 닿아 OverflowError 로 연결이 끊기기 전에)."""
    if value is None and none:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise bad_request(f"{key} 는 정수다", [key])
    if not in_range(value):
        raise bad_request(f"{key} 는 0 이상 2**63 미만이다", [key])
    return value


def str_of(value, key, *, none=False):
    if value is None and none:
        return None
    if not isinstance(value, str):
        raise bad_request(f"{key} 는 글이다", [key])
    return value


def issue_fields(value):
    """`fields` 칸 → 검사한 사전. 모르는 칸·틀린 형은 400, 목록 밖 값은 422 `rejected`."""
    if not isinstance(value, dict):
        raise bad_request("fields 는 객체다", ["fields"])
    unknown = sorted(set(value) - set(ISSUE_FIELDS))
    if unknown:
        raise bad_request("받지 않는 이슈 칸이다", [f"fields.{k}" for k in unknown])
    out = {}
    for k, v in value.items():
        if k in _STR_FIELDS:
            out[k] = str_of(v, f"fields.{k}")
        elif k in ("size", "due"):
            out[k] = str_of(v, f"fields.{k}", none=True)
        elif k == "parent_id":
            out[k] = int_of(v, "fields.parent_id", none=True)
    if "title" in out and not out["title"].strip():
        # `tracker.update` 는 빈 제목을 조용히 흘린다 — API 는 거절로 말한다(2.3 rejected 의 「빈 제목」)
        raise rejected("제목이 비었다")
    doms = _domains()
    for k in ("state", "prio", "kind", "owner", "end_kind", "launch_model", "launch_effort"):
        if k in out and out[k] not in doms[k]:
            raise rejected(f"{k} 가 목록 밖이다: {out[k]!r}", k)
    if out.get("size") and out["size"] not in tracker.SIZES:
        raise rejected(f"size 가 목록 밖이다: {out['size']!r}", "size")
    return out


def _norm(k, v):
    """고치기 비교용 정규형 — `tracker.update` 가 저장하는 꼴과 맞춘다."""
    if k == "title" or k == "assignee":
        return (v or "").strip()
    if k == "tags":
        return tracker.norm_tags(v)
    if k in ("due", "size"):
        return v or None
    return v


def person_login(conn, login):
    """켜진 사람의 아이디(저장된 꼴) — 없거나 꺼졌으면 422 `unknown_person`. 빈 값은 「담당 없음」."""
    login = (login or "").strip()
    if not login:
        return ""
    r = conn.execute("SELECT github_login FROM user WHERE kind='person' AND disabled=0 AND github_login<>''"
                     " AND github_login=? COLLATE NOCASE", (login,)).fetchone()
    if r is None:
        raise ApiError(422, "unknown_person", f"서버에 없거나 꺼진 사람이다: {login}")
    return r["github_login"]


def project_ids(conn, keys):
    """팀 프로젝트 키 목록 → id 목록(순서 유지). 모르는 키는 422 `unknown_project`."""
    if not isinstance(keys, list) or not all(isinstance(k, str) for k in keys):
        raise bad_request("projects 는 키 글의 목록이다", ["projects"])
    out, missing = [], []
    for k in dict.fromkeys(keys):
        r = conn.execute("SELECT id FROM project WHERE key=?", (k,)).fetchone()
        (out.append(r["id"]) if r else missing.append(k))
    if missing:
        raise ApiError(422, "unknown_project", f"서버에 없는 팀 프로젝트다: {', '.join(missing)}")
    return out


def team_refs(conn, ids):
    """번호들이 모두 서버(팀) 이슈인가 — 아니면 422 `personal_ref`(작성자 판단 9 의 두 번째 그물). 전체가 안 보는 요청(`asks.private_ids`)의
    번호는 없는 번호로 친다 — 선행·부모 칸은 읽는 모두에게 번호를 보이므로, 이어 두면 못 보는 사람에게 요청이 있음이 샌다."""
    private = asks.private_ids(conn)
    missing = [i for i in ids if i in private or conn.execute("SELECT 1 FROM issue WHERE id=?", (i,)).fetchone() is None]
    if missing:
        raise ApiError(422, "personal_ref", "팀 이슈가 아닌 번호를 가리킨다", ids=missing)


def tag_repos(tags):
    return [t.strip()[len(REPO_TAG):].strip() for t in (tags or "").split(",")
            if t.strip().startswith(REPO_TAG) and t.strip()[len(REPO_TAG):].strip().lower() not in ("", NO_REPO)]


def team_bound(conn, tags, pids):
    if pids:
        return True
    for key in tag_repos(tags):
        if conn.execute("SELECT 1 FROM repo WHERE key=? AND enabled=1", (key,)).fetchone():
            return True
    return False


def _decision_ref(conn, did):
    """이월 출처·도착 결정 — 전체가 안 보는 요청의 결정은 없는 결정으로 친다(`team_refs` 와 같은 까닭: 이월 칸이 모두에게 읽힌다)."""
    row = tracker.get_decision(conn, did)
    if row is not None and row["issue_id"] in asks.private_ids(conn):
        return None
    return row


def _issue_or_404(conn, iid):
    row = journal.issue_row(conn, iid)
    if row is None:
        raise not_found("이슈")
    return row


# ── 읽기 끝점 ─────────────────────────────────────────────────────────

def my_role(conn, user_id):
    """`me.role` — 팀 작업 손잡이를 보여도 되는가(`admin`·`member`). 관리자가 없는 서버는 모두 `admin` 이다
    (`people_srv.can_admin`, 이슈 #20223 판 3)."""
    from server import people_srv
    return "admin" if people_srv.can_admin(conn, user_id) else "member"


def get_me(ctx):
    conn, who = ctx.conn, ctx.who
    return ok(200, {"login": who.login, "name": who.name, "role": my_role(conn, who.user_id),
                    "token": {"id": who.token_id, "label": who.token_label, "created": who.token_created},
                    "head": journal.head(conn), "epoch": db.epoch(conn), "ranges": db.ranges(conn),
                    "version": version_info(conn, who.version), "install": install_srv.info(conn)}, conn)


def get_changes(ctx):
    req, conn = ctx.req, ctx.conn
    raw_after, raw_limit = req.arg("after", None), req.arg("limit", None)
    if raw_after is None or not raw_after.isdecimal():
        raise bad_request("after 는 0 이상의 정수다(필수)", ["after"])
    limit = CHANGES_LIMIT_DEFAULT
    if raw_limit is not None:
        if not raw_limit.isdecimal() or not 1 <= int(raw_limit) <= CHANGES_LIMIT_MAX:
            raise bad_request(f"limit 은 1~{CHANGES_LIMIT_MAX} 다", ["limit"])
        limit = int(raw_limit)
    after = int(raw_after)
    if after >= INT_MAX:
        raise bad_request("after 는 2**63 미만이다", ["after"])
    head = journal.head(conn)
    if after > head:
        raise ApiError(409, "cursor_ahead", "after 가 서버의 마지막 순번보다 크다 — 서버를 되돌렸다", head=head)
    changes, nxt, head, more = journal.changes_after(conn, after, limit, hide=lambda: asks.hidden_ids(conn, ctx.who.login))
    install_srv.mark_joined(conn, ctx.who.token_id)        # 성공한 길에서만 — 설치 코드가 이은 토큰이 처음 팀에 이어진 때(이슈 #20572)
    return ok(200, {"after": after, "next": nxt, "head": head, "more": more, "changes": changes}, conn)


def get_issue(ctx, iid):
    conn = ctx.conn
    issue = _issue_or_404(conn, iid)
    log_ids = [r["id"] for r in conn.execute("SELECT id FROM issue_log WHERE issue_id=? ORDER BY id", (iid,))]
    authors = journal.log_authors(conn, log_ids)
    ids = lambda sql: [r[0] for r in conn.execute(sql, (iid,))]  # noqa: E731
    return ok(200, {
        "issue": issue,
        "logs": [journal.log_row(conn, i, by=authors.get(i, "")) for i in log_ids],
        "decisions": [journal.decision_row(conn, i)
                      for i in ids("SELECT id FROM issue_decision WHERE issue_id=? ORDER BY id")],
        "reports": [journal.report_row(conn, i) for i in ids("SELECT id FROM issue_report WHERE issue_id=? ORDER BY id")],
        "files": [journal.file_row(conn, i) for i in ids("SELECT id FROM issue_file WHERE issue_id=? ORDER BY id")],
        "todos": [journal.todo_row(conn, i) for i in ids("SELECT id FROM human_todo WHERE issue_id=? ORDER BY id")],
        "commits": [journal.commit_row(conn, i) for i in ids("SELECT id FROM issue_commit WHERE issue_id=? ORDER BY id")],
        "projects": journal.issue_project_keys(conn, iid),
        "deps": journal.issue_dep_ids(conn, iid),
        "seq": issue["sync_seq"],
    }, conn)


def get_people(ctx):
    rows = ctx.conn.execute("SELECT github_login AS login, name, disabled FROM user"
                            " WHERE kind='person' AND github_login<>'' ORDER BY id")
    return ok(200, {"people": [dict(r) for r in rows]}, ctx.conn)


def get_repos(ctx):
    keys = [r[0] for r in ctx.conn.execute("SELECT key FROM repo ORDER BY key")]
    return ok(200, {"repos": [journal.repo_row(ctx.conn, k) for k in keys]}, ctx.conn)


def get_projects(ctx):
    rows = ctx.conn.execute("SELECT key, name, state, brief FROM project ORDER BY key")
    return ok(200, {"projects": [dict(r) for r in rows]}, ctx.conn)


def get_settings(ctx):
    """팀 설정 표(`server/settings.py`, 3.9)의 키마다 지금 쓰이는 값 — `server.` 키와 `tracker` 의 자체 설정은 없다."""
    return ok(200, {"settings": settings.rows(ctx.conn)}, ctx.conn)


# ── 쓰기 끝점 ─────────────────────────────────────────────────────────

def create_issue(ctx):
    conn, who = ctx.conn, ctx.who
    raw, body = ctx.json({"op_id", "fields", "projects", "src", "promoted_from"}, ("op_id", "fields"))
    op_id, src = op_id_of(body["op_id"]), src_of(body.get("src"))
    if src == tracker.ASK_SRC:      # 요청은 `asks.send` 만 만든다 — 일반 끝점에서 출처 글을 빌려 위조하지 못하게(이슈 #20494 M-4)
        raise ApiError(422, "ask_src", "팀원 요청은 보내기로만 만든다")
    fields = issue_fields(body["fields"])
    keys = body.get("projects", [])
    promoted = int_of(body.get("promoted_from"), "promoted_from", none=True)

    def work(j, cleanup):
        pids = project_ids(conn, keys)
        if not team_bound(conn, fields.get("tags", ""), pids):
            raise ApiError(422, "not_team", "팀 이슈가 아니다 — 켜진 팀 레포 태그(repo:<키>)나 팀 프로젝트가 있어야 한다")
        if fields.get("parent_id") is not None:
            team_refs(conn, [fields["parent_id"]])
        if "assignee" in fields:
            fields["assignee"] = person_login(conn, fields["assignee"])
        db.check_ceiling(conn, "issue")
        iid = tracker.create(conn, fields.get("title", ""), src=(src[0], src[1], ""),
                             **{k: fields[k] for k in _CREATE_ARGS if k in fields})
        if iid is None:
            raise rejected("이슈를 만들지 못했다 — 빈 제목·목록 밖 값·크기 없음(idea 가 아니면 size 필수)")
        rest = {k: fields[k] for k in ("end_kind", "launch_model", "launch_effort", "assignee") if fields.get(k)}
        if rest and not tracker.update(conn, iid, **rest):
            raise rejected("이슈 칸을 쓰지 못했다", *rest)
        if fields.get("parent_id") is not None:
            why = tracker.set_parent(conn, iid, fields["parent_id"])
            if why:
                raise rejected(f"부모를 잇지 못했다: {why}")
        conn.execute("UPDATE issue SET created_login=? WHERE id=?", (who.login, iid))
        if fields.get("state") == "done":
            conn.execute("UPDATE issue SET closed_login=?, done_at=COALESCE(done_at, created) WHERE id=?",
                         (who.login, iid))
        if pids and not tracker.set_issue_projects(conn, iid, pids):
            raise rejected("프로젝트를 잇지 못했다")

        def data():
            row = journal.issue_row(conn, iid)
            return {**row, "promoted_from": promoted} if promoted is not None else row
        j.add("issue", "create", iid, issue_id=iid, fields=sorted(fields), data=data)
        if pids:
            j.add("issue_projects", "set", iid, issue_id=iid, fields=["projects"],
                  data={"issue_id": iid, "projects": journal.issue_project_keys(conn, iid)})
        return 201, {"issue": journal.issue_row(conn, iid)}

    return run_write(ctx, op_id, raw, src, work)


def update_issue(ctx, iid):
    conn, who = ctx.conn, ctx.who
    raw, body = ctx.json({"op_id", "fields", "src"}, ("op_id", "fields"))
    op_id, src = op_id_of(body["op_id"]), src_of(body.get("src"))
    fields = issue_fields(body["fields"])

    def work(j, cleanup):
        before = _issue_or_404(conn, iid)
        want = {k: v for k, v in fields.items() if _norm(k, v) != before[k]}
        if "assignee" in want:
            want["assignee"] = person_login(conn, want["assignee"])
        parent = want.pop("parent_id", ...)
        if parent is not ... and parent is not None:
            team_refs(conn, [parent])
        if want:
            tracker.update(conn, iid, **want)
        if parent is not ...:
            why = tracker.set_parent(conn, iid, parent)
            if why:
                raise rejected(f"부모를 잇지 못했다: {why}")
        after = journal.issue_row(conn, iid)
        changed = [k for k in fields if before[k] != after[k]]
        if before["state"] != "done" and after["state"] == "done":
            conn.execute("UPDATE issue SET closed_login=? WHERE id=?", (who.login, iid))
        elif before["state"] == "done" and after["state"] != "done":
            conn.execute("UPDATE issue SET closed_login='' WHERE id=?", (iid,))
        after = journal.issue_row(conn, iid)
        if after["closed_login"] != before["closed_login"]:
            changed.append("closed_login")
        if changed:
            j.add("issue", "update", iid, issue_id=iid, fields=changed, data=lambda: journal.issue_row(conn, iid))
        return 200, {"issue": journal.issue_row(conn, iid) if changed else before, "fields": changed}

    return run_write(ctx, op_id, raw, src, work)


def add_log(ctx, iid):
    conn, who = ctx.conn, ctx.who
    raw, body = ctx.json({"op_id", "text", "at", "src"}, ("op_id", "text"))
    op_id, src = op_id_of(body["op_id"]), src_of(body.get("src"))
    text, at = str_of(body["text"], "text"), at_of(body.get("at"))

    def work(j, cleanup):
        _issue_or_404(conn, iid)
        db.check_ceiling(conn, "issue_log")
        lid = tracker.add_log(conn, iid, text, src=(src[0], src[1], ""), at=at)
        if lid is None:
            raise rejected("빈 로그다")
        j.add("log", "append", lid, issue_id=iid, data=lambda: journal.log_row(conn, lid, by=who.login))
        return 201, {"log": journal.log_row(conn, lid, by=who.login)}

    return run_write(ctx, op_id, raw, src, work)


def _decision_by_seq(conn, iid, seq):
    _issue_or_404(conn, iid)
    r = tracker.decision_by_addr(conn, iid, seq)
    if r is None:
        raise not_found("결정")
    return r["id"]


def _closed(conn, did):
    """열린 결정이 아니다 — 답이 먼저 왔으면 409 `already_answered`, 그 밖이면 409 `not_open`(둘 다 지금 행)."""
    row = journal.decision_row(conn, did)
    if row["state"] == "answered":
        return ApiError(409, "already_answered", "먼저 온 답이 있다", decision=row)
    return ApiError(409, "not_open", f"답할 수 없는 결정 상태다: {row['state']}", decision=row)


def add_decision(ctx, iid):
    conn, who = ctx.conn, ctx.who
    raw, body = ctx.json({"op_id", "log_text", "log_id", "title", "body", "options", "default_opt", "default_note",
                          "step", "carried_from", "at", "src"}, ("op_id", "title"))
    op_id, src = op_id_of(body["op_id"]), src_of(body.get("src"))
    if "log_text" in body and "log_id" in body:
        raise bad_request("log_text 와 log_id 는 하나만 싣는다", ["log_text", "log_id"])
    log_text = str_of(body.get("log_text"), "log_text", none=True)
    log_id = int_of(body.get("log_id"), "log_id", none=True)
    title, text = str_of(body["title"], "title"), str_of(body.get("body", ""), "body")
    options = body.get("options", [])
    if not isinstance(options, list) or not all(isinstance(o, str) for o in options):
        raise bad_request("options 는 글의 목록이다", ["options"])
    default_opt = int_of(body.get("default_opt"), "default_opt", none=True)
    default_note = str_of(body.get("default_note", ""), "default_note")
    step = str_of(body.get("step", ""), "step")
    carried_from = int_of(body.get("carried_from"), "carried_from", none=True)
    at = at_of(body.get("at"))
    if not title.strip():
        raise rejected("결정 제목이 비었다")
    if step and step not in tracker.STEPS:
        raise rejected(f"모르는 단계다: {step!r}", "step")

    def work(j, cleanup):
        _issue_or_404(conn, iid)
        if carried_from is not None and _decision_ref(conn, carried_from) is None:
            raise rejected(f"이월 출처 결정이 없다: {carried_from}")
        lid = log_id
        log = None
        if log_id is not None:
            r = conn.execute("SELECT issue_id FROM issue_log WHERE id=?", (log_id,)).fetchone()
            if r is None or r["issue_id"] != iid:
                raise rejected(f"이 이슈의 로그가 아니다: {log_id}")
        if log_text is not None:
            db.check_ceiling(conn, "issue_log")
            line = log_text.strip()
            if line and not line.startswith("[결정 필요]"):
                line = f"[결정 필요] {line}"
            lid = tracker.add_log(conn, iid, line, src=(src[0], src[1], ""), at=at)
            if lid is None:
                raise rejected("빈 결정 로그다")
            j.add("log", "append", lid, issue_id=iid, data=lambda: journal.log_row(conn, lid, by=who.login))
            log = journal.log_row(conn, lid, by=who.login)
        db.check_ceiling(conn, "issue_decision")
        try:
            did = tracker.add_decision(conn, iid, log_id=lid, title=title, body=text, options=options,
                                       default_opt=default_opt, default_note=default_note,
                                       carried_from=carried_from, at=at, step=step)
        except sqlite3.IntegrityError as e:
            raise rejected(f"결정을 넣지 못했다(이미 결정에 묶인 로그?): {e}") from None
        j.add("decision", "create", did, issue_id=iid, data=lambda: journal.decision_row(conn, did))
        return 201, {"decision": journal.decision_row(conn, did), "log": log}

    return run_write(ctx, op_id, raw, src, work)


def answer_decision(ctx, iid, seq):
    conn, who = ctx.conn, ctx.who
    raw, body = ctx.json({"op_id", "answer", "answer_opt", "answered_by", "at", "src"},
                         ("op_id", "answer", "answered_by"))
    op_id, src = op_id_of(body["op_id"]), src_of(body.get("src"))
    answer, by = str_of(body["answer"], "answer"), str_of(body["answered_by"], "answered_by")
    answer_opt = int_of(body.get("answer_opt"), "answer_opt", none=True)
    at = at_of(body.get("at"))

    def work(j, cleanup):
        did = _decision_by_seq(conn, iid, seq)
        opts = tracker.decision_options(tracker.get_decision(conn, did))
        if tracker.is_page_opts(opts) and not tracker.page_answer_ok(opts, answer_opt, answer):
            # 비밀값 카드(이슈 #20726) — 옛 판 관제소는 보통 카드로 보여 사람이 값을 글로 적을 수 있다. 온 글은 되돌려 주지 않는다.
            raise rejected("비밀값은 청한 관제소의 값 넣는 화면에서만 받는다" if tracker.is_secret_opts(opts) else
                           "확인자는 청한 관제소의 발사문 화면에서만 띄운다")
        if not tracker.answer_decision(conn, did, answer=answer, answer_opt=answer_opt, by=by, at=at,
                                       expect_state="open"):
            raise _closed(conn, did)
        conn.execute("UPDATE issue_decision SET answered_login=? WHERE id=?", (who.login, did))
        j.add("decision", "answer", did, issue_id=iid,
              fields=["state", "answer", "answer_opt", "answered_at", "answered_by", "answered_login"],
              data=lambda: journal.decision_row(conn, did))
        return 200, {"decision": journal.decision_row(conn, did)}

    return run_write(ctx, op_id, raw, src, work)


def set_decision_state(ctx, iid, seq):
    conn = ctx.conn
    raw, body = ctx.json({"op_id", "state", "carried_to", "src"}, ("op_id", "state"))
    op_id, src = op_id_of(body["op_id"]), src_of(body.get("src"))
    state = str_of(body["state"], "state")
    carried_to = int_of(body.get("carried_to"), "carried_to", none=True)
    if state not in DECISION_SET_STATES:
        raise rejected(f"결정 상태는 {'·'.join(DECISION_SET_STATES)} 가운데 하나다", "decision_state")

    def work(j, cleanup):
        did = _decision_by_seq(conn, iid, seq)
        if carried_to is not None and _decision_ref(conn, carried_to) is None:
            raise rejected(f"이월한 곳의 결정이 없다: {carried_to}")
        if not tracker.set_decision_state(conn, did, state, expect_state="open"):
            raise _closed(conn, did)
        fields = ["state"]
        if carried_to is not None:
            tracker.link_decision_carried(conn, did, carried_to)
            fields.append("carried_to")
        j.add("decision", "update", did, issue_id=iid, fields=fields, data=lambda: journal.decision_row(conn, did))
        return 200, {"decision": journal.decision_row(conn, did)}

    return run_write(ctx, op_id, raw, src, work)


def add_commit(ctx, iid):
    conn = ctx.conn
    raw, body = ctx.json({"op_id", "sha", "subject", "at", "branch", "source", "gh_repo", "src"}, ("op_id", "sha"))
    op_id, src = op_id_of(body["op_id"]), src_of(body.get("src"))
    vals = {k: str_of(body.get(k, ""), k) for k in ("sha", "subject", "at", "branch", "source", "gh_repo")}
    sha = vals["sha"].strip().lower()
    if not tracker._SHA_RE.match(sha):
        raise rejected(f"커밋 sha 꼴이 아니다: {vals['sha']!r}")

    def work(j, cleanup):
        _issue_or_404(conn, iid)
        r = conn.execute("SELECT id FROM issue_commit WHERE issue_id=? AND sha=?", (iid, sha)).fetchone()
        if r is not None:
            # 이미 있다 — 빈 gh_repo 를 채우는 `commit_add` 의 보강도 하지 않는다(일지에 없는 변경이 된다).
            return 200, {"commit": journal.commit_row(conn, r["id"]), "dup": True}
        db.check_ceiling(conn, "issue_commit")
        cid = tracker.commit_add(conn, iid, sha, subject=vals["subject"], at=vals["at"], branch=vals["branch"],
                                 source=vals["source"], gh_repo=vals["gh_repo"])
        if not isinstance(cid, int):
            raise rejected("커밋을 넣지 못했다")
        j.add("commit", "append", cid, issue_id=iid, data=lambda: journal.commit_row(conn, cid))
        return 201, {"commit": journal.commit_row(conn, cid)}

    return run_write(ctx, op_id, raw, src, work)


def set_projects(ctx, iid):
    conn = ctx.conn
    raw, body = ctx.json({"op_id", "projects", "src"}, ("op_id", "projects"))
    op_id, src = op_id_of(body["op_id"]), src_of(body.get("src"))
    keys = body["projects"]

    def work(j, cleanup):
        _issue_or_404(conn, iid)
        pids = project_ids(conn, keys)
        before = journal.issue_project_keys(conn, iid)
        if not tracker.set_issue_projects(conn, iid, pids):
            raise rejected("프로젝트를 잇지 못했다")
        after = journal.issue_project_keys(conn, iid)
        if after != before:
            j.add("issue_projects", "set", iid, issue_id=iid, fields=["projects"],
                  data={"issue_id": iid, "projects": after})
        return 200, {"projects": after}

    return run_write(ctx, op_id, raw, src, work)


def set_deps(ctx, iid):
    conn = ctx.conn
    raw, body = ctx.json({"op_id", "deps", "src"}, ("op_id", "deps"))
    op_id, src = op_id_of(body["op_id"]), src_of(body.get("src"))
    deps = body["deps"]
    if not isinstance(deps, list) or not all(in_range(d) for d in deps):
        raise bad_request("deps 는 이슈 번호의 목록이다", ["deps"])
    deps = list(dict.fromkeys(deps))

    def work(j, cleanup):
        _issue_or_404(conn, iid)
        team_refs(conn, [d for d in deps if d != iid])
        before = journal.issue_dep_ids(conn, iid)
        for d in before:
            if d not in deps:
                tracker.remove_dep(conn, iid, d)
        for d in deps:
            if d not in before:
                why = tracker.add_dep(conn, iid, d)
                if why:
                    raise rejected(f"선행을 잇지 못했다: {why}")
        after = journal.issue_dep_ids(conn, iid)
        if after != before:
            j.add("issue_deps", "set", iid, issue_id=iid, fields=["deps"], data={"issue_id": iid, "deps": after})
        return 200, {"deps": after}

    return run_write(ctx, op_id, raw, src, work)


def set_todo(ctx, tid):
    conn, who = ctx.conn, ctx.who
    raw, body = ctx.json({"op_id", "done", "src"}, ("op_id", "done"))
    op_id, src = op_id_of(body["op_id"]), src_of(body.get("src"))
    if not isinstance(body["done"], bool):
        raise bad_request("done 은 true·false 다", ["done"])
    done = body["done"]

    def work(j, cleanup):
        row = journal.todo_row(conn, tid)
        if row is None:
            raise not_found("할 일")
        if done and tracker.todo_done(conn, tid):
            conn.execute("UPDATE human_todo SET done_login=? WHERE id=?", (who.login, tid))
        elif not done and tracker.todo_undone(conn, tid):
            conn.execute("UPDATE human_todo SET done_login='' WHERE id=?", (tid,))
        else:
            return 200, {"todo": row}
        j.add("todo", "update", tid, issue_id=row["issue_id"], fields=["done_at", "done_login"],
              data=lambda: journal.todo_row(conn, tid))
        return 200, {"todo": journal.todo_row(conn, tid)}

    return run_write(ctx, op_id, raw, src, work)


# ── 사내 로그인 코드(이슈 #20219 판 2) ────────────────────────────────

def post_login_code(ctx):
    """`POST /login-code` — 콘솔이 사내 주소 로그인에 쓸 60초 일회용 코드를 받는다. 일지·`op_id` 없는 쓰기다(코드 행은
    동기화 대상이 아니다). 차례: 본문(400·415) → 서버 스위치(403 `relay_off`) → 이 토큰이 「도메인으로 열기」 허용
    토큰인가(403 `relay_not_allowed`, 연결 받기 `relay._admit` 와 같은 판정) → 사내 주소가 있는가(404 `lan_off`)."""
    from server import conf, relay, webauth
    _raw, body = ctx.json(("state",), required=("state",))
    state = body["state"]
    if not isinstance(state, str) or not webauth.STATE_RE.fullmatch(state):
        raise bad_request("state 는 32~128자의 [A-Za-z0-9_-] 다", ["state"])
    if not relay.enabled(ctx.conn):
        raise ApiError(403, "relay_off", "팀 서버의 「도메인으로 열기」 스위치가 꺼져 있다")
    if relay.grant_of(ctx.conn, ctx.who.user_id) != ctx.who.token_id:
        raise ApiError(403, "relay_not_allowed", "포털에서 이 PC 의 「도메인으로 열기」를 허용하지 않았다")
    if not conf.lan_url():
        raise ApiError(404, "lan_off", "이 팀 서버에는 사내 주소(server.lan_url)가 없다")
    code = webauth.code_issue(ctx.conn, ctx.who.user_id, ctx.who.token_id, state)
    return json_response(200, {"code": code, "expires_in": webauth.CODE_SECONDS},
                         headers=(("Cache-Control", "no-store"),))


# ── 설치 코드(이슈 #20572) ────────────────────────────────────────────

NO_STORE = (("Cache-Control", "no-store"),)
INSTALL_CODE_MAX_BYTES = 4096
HOST_MAX = 200


def post_install_code(req):
    """`POST /install-code` — 새 PC 의 설치가 포털에서 받은 코드를 연결 토큰으로 바꾼다. 인증 없이 받는 둘째 끝점이라
    `endpoint()` 를 지나지 않는다(판 문·세대 검사·`touch` 도 없다). 본문 `{"code", "host"}`, `host` 는 받되 저장하지 않는다.

    오류 답에도 `Cache-Control: no-store` 를 단다. 403 `code_invalid` 는 없는 코드·탄 코드·낡은 코드·꺼진 사람·주인 다른 토큰이
    글자까지 같은 답이다. 409 `token_full` 은 맞는 코드에만 가므로 이 규칙을 깨지 않는다. 답에 다른 끝점의 공통 칸(`epoch`·`seq`)은
    싣지 않는다."""
    try:
        return _install_code(req)
    except ApiError as e:
        e.headers = tuple(e.headers) + NO_STORE
        raise


def _install_code(req):
    _raw, body = Ctx(None, req, None).json(("code", "host"), required=("code",))
    if not isinstance(body["code"], str):
        raise bad_request("code 는 글이다", ["code"])
    host = body.get("host", "")
    if not isinstance(host, str) or len(host) > HOST_MAX:
        raise bad_request(f"host 는 {HOST_MAX}자까지의 글이다", ["host"])
    scheme, _, token = (req.headers.get("Authorization") or "").strip().partition(" ")
    bearer = token.strip() if scheme.lower() == "bearer" else None
    conn = db.connect()
    try:
        try:
            out = install_srv.redeem(conn, body["code"], bearer)
        except install_srv.Invalid:
            raise ApiError(403, "code_invalid", "설치 코드가 맞지 않다 — 포털의 「관제소 설치」에서 명령을 새로 받는다") from None
        except conntoken.TooMany:
            raise ApiError(409, "token_full", "연결 토큰이 10개다 — 포털의 내 연결 토큰에서 하나를 폐기하고 같은 명령을 다시 친다") from None
    finally:
        conn.close()
    return json_response(200, out, headers=NO_STORE)


# ── 라우트 ────────────────────────────────────────────────────────────

def _table():
    """경로 → 끝점(번호가 든 경로). 리포트·첨부 끝점은 `server/blobs.py`, 팀 작업 끝점은 `server/tjobs.py`, 팀원 요청 끝점은 `server/asks_api.py` 가 든다."""
    from server import asks_api, blobs, tjobs
    rows = [
        ("GET", r"/issues/(\d+)", get_issue),
        ("POST", r"/issues/(\d+)", update_issue),
        ("POST", r"/issues/(\d+)/logs", add_log),
        ("POST", r"/issues/(\d+)/decisions", add_decision),
        ("POST", r"/issues/(\d+)/decisions/(\d+)/answer", answer_decision),
        ("POST", r"/issues/(\d+)/decisions/(\d+)", set_decision_state),
        ("POST", r"/issues/(\d+)/commits", add_commit),
        ("POST", r"/issues/(\d+)/projects", set_projects),
        ("POST", r"/issues/(\d+)/deps", set_deps),
        ("POST", r"/todos/(\d+)", set_todo),
    ] + blobs.ROUTES + tjobs.ROUTES + asks_api.ROUTES
    return [(m, re.compile(API + p), fn) for m, p, fn in rows]


def endpoint(fn, *, gate=True, who="person"):
    """끝점 → 라우트 핸들러: 연결을 열고, 인증하고, 주체 종류를 재고(`who` — 사람 끝점에 기계 토큰, 기계 끝점에 사람 토큰은
    403, `person` 끝점에 요청 토큰은 403 `ask_only`, `ask` 끝점은 사람의 두 토큰을 다 받는다), 판 문을 지나(`gate`), 세대를 잰 뒤 부른다. 차례가 곧 우선이다 — 401 이 403 보다, 403 이 426 보다, 426 이 410 보다
    먼저고, 거절돼도 인증이 토큰의 `last_version` 을 이미 적었다."""
    def handler(req):
        conn = db.connect()
        try:
            ctx = Ctx(conn, req, authenticate(conn, req))
            check_kind(ctx.who, who)
            if gate:
                hit = version_gate.check(req.headers, app.version_pair(), version_lag(conn))
                if hit is not None:
                    raise _upgrade_error(hit[1])
            check_epoch(conn, req)
            return fn(ctx)
        finally:
            conn.close()
    handler.__name__ = getattr(fn, "__name__", "endpoint")
    return handler


_GATED_ROW = {"reports": ("SELECT issue_id FROM issue_report WHERE id=?", "리포트"),
              "files": ("SELECT issue_id FROM issue_file WHERE id=?", "첨부"),
              "todos": ("SELECT issue_id FROM human_todo WHERE id=?", "할 일")}


def ask_gate(ctx, method, segment, num):
    """번호를 받는 경로의 문(이슈 #20494, 설계서 5.2·5.4) — 끝점을 부르기 **전에** 서고, 본문은 읽지 않는다.

    `segment` 는 경로의 첫 마디(`issues`·`reports`·`files`·`todos`), `num` 은 그 마디의 번호다. 리포트·첨부·할 일은 그 행의
    이슈 번호를 먼저 찾는다. 차례는 ① 없거나 못 보면 그 개체의 404 — 없는 번호와 못 보는 번호가 같은 코드·글이고 본문 검사보다
    앞이라 400 과 404 의 차이로도 안 샌다 ② 쓰기(POST)인데 볼 수 있는 요청이면 409 `use_ask`. ②가 ①보다 앞서면 못 보는
    사람에게 409 가 숨은 번호가 있음을 알린다."""
    conn = ctx.conn
    if segment == "issues":
        what = "이슈"
        iid = num if conn.execute("SELECT 1 FROM issue WHERE id=?", (num,)).fetchone() is not None else None
    else:
        sql, what = _GATED_ROW[segment]
        row = conn.execute(sql, (num,)).fetchone()
        iid = row[0] if row is not None else None
    if iid is None or not asks.can_see(conn, ctx.who.login, iid):
        raise not_found(what)
    if method == "POST" and asks.ask_of(conn, iid) is not None:
        raise ApiError(409, "use_ask", "팀원 요청 이슈는 일반 끝점으로 쓰지 못한다 — 팀원 요청 화면(또는 team-ask)에서 한다")


def _dispatcher(method):
    table = None

    def dispatch(ctx):
        nonlocal table
        if table is None:
            table = [row for row in _table() if row[0] == method]
        for _, rx, fn in table:
            m = rx.fullmatch(ctx.req.path)
            if m:
                ids = [int(g) for g in m.groups()]
                if not all(in_range(i) for i in ids):
                    raise bad_request("경로의 번호는 0 이상 2**63 미만이다", ["path"])
                segment = ctx.req.path[len(API) + 1:].split("/", 1)[0]
                if segment in ("issues", "reports", "files", "todos"):
                    ask_gate(ctx, method, segment, ids[0])
                return fn(ctx, *ids)
        raise ApiError(404, "not_found", "없는 경로다")
    dispatch.__name__ = f"dispatch_{method.lower()}"
    return dispatch


def routes():
    """서버 라우트 표에 더할 행 — `app.default_routes` 가 싣는다. 번호가 든 경로는 접두 행 하나가 받고 안에서 고른다.
    접두 POST 행의 본문 상한은 가장 큰 첨부 몫이고, 끝점마다 제 상한(JSON 1 MiB 등)으로 다시 잰다."""
    from server import askfile, asks_api, blobs, console_settings, tjobs, usage_srv
    Route = app.Route
    return [
        Route("GET", f"{API}/me", endpoint(get_me, gate=False), name="me"),
        Route("GET", f"{API}/changes", endpoint(get_changes), name="changes"),
        Route("GET", f"{API}/people", endpoint(get_people), name="people"),
        Route("GET", f"{API}/repos", endpoint(get_repos), name="repos"),
        Route("GET", f"{API}/projects", endpoint(get_projects), name="projects"),
        Route("GET", f"{API}/settings", endpoint(get_settings), name="settings"),
        Route("POST", f"{API}/issues", endpoint(create_issue), name="issue-create"),
        Route("GET", f"{API}/issues/", endpoint(_dispatcher("GET")), prefix=True, name="issue-get"),
        Route("GET", f"{API}/reports/", endpoint(_dispatcher("GET")), prefix=True, name="report-get"),
        Route("GET", f"{API}/files/", endpoint(_dispatcher("GET")), prefix=True, name="file-get"),
        Route("POST", f"{API}/issues/", endpoint(_dispatcher("POST")), prefix=True,
              max_bytes=blobs.max_body(), name="issue-write"),
        Route("POST", f"{API}/todos/", endpoint(_dispatcher("POST")), prefix=True, name="todo-write"),
        # 팀원 요청(이슈 #20494) — 요청 토큰도 쓰는 끝점(`who="ask"`), 판 문 밖. 쓰기 접두 행의 상한은 파일 하나(20MB)이고 JSON 끝점은 1 MiB 로 다시 잰다
        Route("GET", f"{API}/asks", endpoint(asks_api.get_asks, gate=False, who="ask"), name="asks"),
        Route("GET", f"{API}/asks/", endpoint(_dispatcher("GET"), gate=False, who="ask"), prefix=True, name="ask-get"),
        Route("POST", f"{API}/asks/", endpoint(_dispatcher("POST"), gate=False, who="ask"), prefix=True,
              max_bytes=askfile.MAX_BYTES, name="ask-write"),
        Route("POST", f"{API}/login-code", endpoint(post_login_code), name="login-code"),
        # 설치 코드(이슈 #20572) — 인증 없이 받는 둘째 끝점(첫째는 `health`). 판 문·세대 검사 밖, 본문은 4 KiB 까지
        Route("POST", f"{API}/install-code", post_install_code, max_bytes=INSTALL_CODE_MAX_BYTES, name="install-code"),
        # 팀 사용량 합계(이슈 #20436 판 4) — 사람 토큰만, 판 문 안. 일지에 싣지 않는다(`server/usage_srv.py`)
        Route("POST", f"{API}/usage", endpoint(usage_srv.post_usage), name="usage-put"),
        Route("GET", f"{API}/usage", endpoint(usage_srv.get_usage), name="usage"),
        Route("POST", f"{API}/usage/clear", endpoint(usage_srv.clear_usage), name="usage-clear"),
        # 팀 기본값·잠금(이슈 #20575) — 사람 토큰만, 판 문 안. 글자 키 경로라 정수 디스패처를 안 지나고 이 모듈의 처리기가 바로 받는다
        Route("GET", f"{API}/console-settings", endpoint(console_settings.get_settings), name="console-settings"),
        Route("POST", f"{API}/console-settings/", endpoint(console_settings.post), prefix=True,
              name="console-settings-write"),
        # 팀 주기 작업(이슈 #20223 판 3) — 실행기 셋은 기계 토큰만, 판 문 밖(실행기는 콘솔이 아니다)
        Route("POST", f"{API}/teamjobs/register", endpoint(tjobs.register, gate=False, who="machine"),
              name="teamjobs-register"),
        Route("POST", f"{API}/teamjobs/turn", endpoint(tjobs.turn, gate=False, who="machine"), name="teamjobs-turn"),
        Route("POST", f"{API}/teamjobs/result", endpoint(tjobs.result, gate=False, who="machine"),
              name="teamjobs-result"),
        Route("GET", f"{API}/teamjobs", endpoint(tjobs.get_jobs), name="teamjobs"),
        Route("GET", f"{API}/teamjobs/", endpoint(_dispatcher("GET")), prefix=True, name="teamjobs-get"),
        Route("POST", f"{API}/teamjobs/", endpoint(_dispatcher("POST")), prefix=True, name="teamjobs-write"),
    ]
