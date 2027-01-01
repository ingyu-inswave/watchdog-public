"""팀 사본 동기화의 바탕(이슈 #2294 판 C) — 설정 키, 서버 부르기, 끊김·거절 표시. 보내기(`teampush`)·받기(`teampull`)·
서버 먼저 만들기가 함께 쓴다.

**바탕 함수의 주인은 이 모듈이다**(판 C 작업 4가 만들었다). 뒤 작업(스레드·`run_cycle`·`remote_first`·담당 문턱·`status`
·합류)은 이 파일에 덧붙이기만 하고 여기 함수를 다시 정의하지 않는다.

- **설정**은 `setting` 표의 `team.*` 키다 — `team.login`·`team.pc`·`team.epoch`(합류가 적는다), `team.state`(`ok`·
  `refused`·`upgrade`·`left`, 비면 `ok`),`team.down_until`·`team.backoff`·`team.down_tries`(끊김 표시), `team.recheck_at`(거절
  뒤 `GET /me` 다시 볼 시각), `team.resync`(`1` 이면 처음부터 다시 받을 때까지 보내기를 멈춘다), `team.last_push`.
- **서버 부르기**는 모두 `api()` 를 지난다 — `teamapi.call` 에 세대 머리 `X-Watchdog-Epoch` 를 싣는다. JSON 본문은
  **바이트 그대로** 보낸다(서버의 `op_id` 지문이 날 본문 sha256 이라, 다시 보낼 때 같은 바이트여야 한다).
- **실패 응답의 갈래**는 `on_http_fail()` 한 자리다 — 끊김(0·5xx)은 미루기 표시, 401·426 은 거절 표시, 410
  `epoch_changed`·409 `cursor_ahead` 는 다시 받기 표시. 그 밖은 부르는 쪽이 줄을 막는다(`"http"`).
- **시각**은 모두 `now_str(now)` 를 지난다 — 시험이 시계를 넘길 수 있게.
- **서버 먼저**(작업 6, spec 3.5·3.8)는 `remote_first` 한 자리다 — 호출자 연결이 트랜잭션 안이거나, 거절·끊김 표시가
  섰으면 망을 부르지 않고 곧바로 실패(`Remote.ok` 거짓)를 돌려준다. 팀 판정은 `judge`, 부모 상속은 `inherit` 다.
- **`team-sync` 스레드**(작업 5)는 콘솔 하나에 하나다 — `POLL_SEC` 마다(또는 `wake()` 로 곧바로) `run_cycle` 한 바퀴를
  돈다. 바퀴의 차례는 거절 → 다시 받기 → 끊김 → 보내기 → 올리기(`teampromote.auto_pending`) → 받기 → 본문이다. 받기 설정은 `team.cursor`·`team.head`·
  `team.last_pull`·`team.caught_up`(첫 따라잡기가 끝났다)·`team.orphans`(세대가 바뀐 뒤 서버에 없는 팀 기록).
- **사본 DB**(`is_copy`, 이슈 #20029)면 바깥 서버를 부르지 않는다 — `can_talk` 이 거짓, `run_cycle` 이 `"copy"`, `api` 가 코드 0 이다.
- **거절 풀기·합류·떠나기**(작업 11)는 `probe_me`(10분마다 `GET /me` 한 번, `recheck_now` 가 당긴다)·`join`·`leave` 다.

맨 위에서는 표준 라이브러리와 뿌리 모듈(`tracker`·`teamapi`·`teamrange`)만 싣는다."""
import contextlib
import dataclasses
import datetime
import hashlib
import json
import os
import secrets
import sys
import threading
import traceback

import secretary_ledger
import teamapi
import teamrange
import tracker

JSON_TIMEOUT = 5          # JSON 요청 기다림 상한(초, 소켓 시간 초과)
BLOB_TIMEOUT = 30         # 리포트·첨부 본문 — 본문을 올리는 CLI(`bin/issue-report`·`bin/req-check`)는 이것 + 연결 상한(`teamapi.CONNECT_TIMEOUT`) + DB 잠금(`tracker.BUSY_TIMEOUT_SEC`)보다 오래 기다린다(60초, 그물 tests/test_team_offline.py)
BACKOFF_FIRST = 5         # 끊긴 뒤 첫 미루기
BACKOFF_MAX = 300         # 미루기 상한(두 배씩, 5분)
RECHECK_SEC = 600         # 401·426 뒤 `GET /me` 다시 보기
POLL_SEC = 2              # 스레드 한 바퀴 사이(보낼 칸 훑기)
PULL_EVERY = 30           # 받기 주기(초) — 보내기 성공 직후·「지금 맞추기」는 기다리지 않는다
CS_FILL_RETRY = 60        # 팀 값 사본 채우기(`teamset.fill`)를 못 마쳤을 때 다시 해 보는 간격(초) — 서버를 부르는 빈도의 상한이라 코드 상수

TS = "%Y-%m-%dT%H:%M:%S"  # tracker._now() 꼴
JSON_CTYPE = "application/json; charset=utf-8"


# ── 설정 ──────────────────────────────────────────────────────────────

def setting(conn, key, default=""):
    """`team.*` 설정 하나 — 없으면 `default`."""
    return tracker.setting_get(conn, key, default)


def set_setting(conn, key, value):
    """설정 하나를 적고 **커밋한다** — 열린 트랜잭션(특히 `teamschema.applying`) 안에서는 부르지 않는다."""
    tracker.setting_set(conn, key, value)


def _clear(conn, *keys):
    conn.execute(f"DELETE FROM setting WHERE key IN ({', '.join('?' for _ in keys)})", keys)
    conn.commit()


def login(conn):
    return setting(conn, "team.login")


def pc(conn):
    return setting(conn, "team.pc")


def epoch(conn):
    return setting(conn, "team.epoch")


def now_str(now=None):
    """시각 글(`tracker._now()` 꼴). `now` 가 오면 그 시각(`datetime` 이나 같은 꼴의 글), 아니면 지금."""
    if now is None:
        return tracker._now()
    if isinstance(now, datetime.datetime):
        return now.strftime(TS)
    return str(now)


def plus(now, sec):
    """`now` 에서 `sec` 초 뒤의 시각 글."""
    return (datetime.datetime.strptime(now_str(now), TS) + datetime.timedelta(seconds=int(sec))).strftime(TS)


# ── 서버 부르기 ───────────────────────────────────────────────────────

COPY_MSG = "사본 DB 로 뜬 콘솔이다 — 산 콘솔 이름으로 팀 서버와 맞추지 않는다"


def is_copy(conn):
    """이 연결의 DB 가 운영 자리가 아니고 서버가 루프백이 아닌가(`teamapi.is_copy`) — 떠 간 DB 에는 `team.pc`·`team.state=ok` 가
    그대로 있고 토큰 파일도 같아, 맞추면 사본에서 고친 팀 이슈가 산 콘솔 이름으로 서버에 올라간다(이슈 #20029)."""
    return teamapi.is_copy(conn.execute("PRAGMA database_list").fetchone()[2])


def api(conn, method, path, *, json_bytes=None, data=None, ctype=None, query=None, timeout=15):
    """서버 끝점 하나 → `(코드, 사전 또는 바이트, 머리)`. 세대 머리를 싣고, `json_bytes` 는 그 바이트 그대로
    JSON 으로 보낸다. 상태(끊김·거절)는 고치지 않는다 — 그것은 `on_http_fail`. 주소가 설정되지 않았으면 못 닿음과
    같이 코드 0. 사본 DB(`is_copy`)면 부르지 않고 코드 0 과 `error='copy'`."""
    if is_copy(conn):
        return 0, {"error": "copy", "message": COPY_MSG}, {}
    headers = {}
    ep = epoch(conn)
    if ep:
        headers["X-Watchdog-Epoch"] = ep
    if json_bytes is not None:
        data, ctype = json_bytes, JSON_CTYPE
    try:
        return teamapi.call(method, path, data=data, ctype=ctype, query=query, headers=headers, timeout=timeout)
    except teamapi.NotConfigured as e:
        return 0, {"error": "net", "message": str(e)}, {}


# ── 상태 ──────────────────────────────────────────────────────────────

def can_talk(conn, now=None):
    """보내기·받기를 해도 되나 — 합류했고, 거절 표시가 없고(`team.state` 가 `ok` 거나 비었다), 끊김 표시가 지났고,
    사본 DB 가 아니다."""
    if not teamrange.joined(conn) or is_copy(conn):
        return False
    if setting(conn, "team.state") not in ("", "ok"):
        return False
    until = setting(conn, "team.down_until")
    return not until or until <= now_str(now)


def backoff_after(tries):
    """연속 실패 `tries` 번 뒤의 미루기(초) — 5·10·20·…, 상한 300."""
    return min(BACKOFF_MAX, BACKOFF_FIRST * 2 ** (max(1, int(tries)) - 1))


def mark_down(conn, *, retry_after=None, now=None):
    """끊김 표시 — 연속 실패 수를 하나 올리고 `team.backoff` = `retry_after` 또는 `backoff_after(실패 수)`,
    `team.down_until` = 지금 + 그 값. 미루기(초)를 돌려준다.

    표시가 이미 서 있으면 같은 끊김이다 — 함께 나간 요청(이슈 하나의 그림 여럿)이 저마다 실패해도 수를 올리지 않는다. 서버가 말한
    기다림(`retry_after`)이 더 길면 기한만 늘린다."""
    tries, until = int(setting(conn, "team.down_tries") or 0), setting(conn, "team.down_until")
    if until and until > now_str(now):
        if not retry_after or plus(now, int(retry_after)) <= until:
            return int(setting(conn, "team.backoff") or 0)
    else:
        tries += 1
    wait = int(retry_after) if retry_after else backoff_after(tries)
    set_setting(conn, "team.down_tries", tries)
    set_setting(conn, "team.backoff", wait)
    set_setting(conn, "team.down_until", plus(now, wait))
    return wait


def mark_up(conn):
    """끊김 표시를 지운다(미루기·기한·실패 수)."""
    _clear(conn, "team.backoff", "team.down_until", "team.down_tries")


def on_refused(conn, code, *, now=None):
    """401 → `team.state='refused'`, 426 → `'upgrade'`, `team.recheck_at` = 지금 + `RECHECK_SEC`. 보낼 칸·로컬
    쓰기는 건드리지 않는다."""
    set_setting(conn, "team.state", "upgrade" if int(code) == 426 else "refused")
    set_setting(conn, "team.recheck_at", plus(now, RECHECK_SEC))


def _retry_after(headers):
    try:
        v = int(str((headers or {}).get("retry-after", "")).strip())
    except ValueError:
        return None
    return v if v > 0 else None


def on_http_fail(conn, code, body, headers, *, now=None):
    """실패 응답 갈래의 **유일한 자리** → `"net"`·`"refused"`·`"resync"`·`"http"`. 커밋하므로 트랜잭션 밖에서 부른다.
    0·5xx → 끊김 표시(503 이면 `Retry-After`), 401·426 → 거절 표시, 410 `epoch_changed`(응답 `epoch` 로
    `team.epoch` 를 바꾼다)·409 `cursor_ahead` → `team.resync='1'`, 그 밖 → `"http"`(부르는 쪽이 줄을 막는다)."""
    code = int(code or 0)
    err = body.get("error", "") if isinstance(body, dict) else ""
    if code == 0 or 500 <= code <= 599:
        mark_down(conn, retry_after=_retry_after(headers) if code == 503 else None, now=now)
        return "net"
    if code in (401, 426):
        on_refused(conn, code, now=now)
        return "refused"
    if code == 410 and err == "epoch_changed":
        if isinstance(body, dict) and body.get("epoch"):
            set_setting(conn, "team.epoch", body["epoch"])
        set_setting(conn, "team.resync", "1")
        return "resync"
    if code == 409 and err == "cursor_ahead":
        set_setting(conn, "team.resync", "1")
        return "resync"
    return "http"


# ── 서버 먼저(작업 6, spec 3.5·3.8) ───────────────────────────────────

GAINED_LOG = "팀 조건이 됐다 — 올리려면 팀으로 올리기"


@dataclasses.dataclass
class Remote:
    """서버 먼저 부르기 한 번의 결과. `reason` 은 성공이면 `""`, 아니면 `"in_tx"`(호출자가 트랜잭션 안)·`"down"`
    (끊김 표시)·`"refused"`(거절·떠남 표시, 또는 이번 401·426)·`"net"`·`"resync"`·`"http"`(`on_http_fail` 의 갈래)."""
    ok: bool
    code: int
    body: object
    reason: str
    op_id: str


def new_op_id(conn):
    """서버 먼저 쓰기의 `op_id` — `<team.pc>-rf-<임의 12자>`."""
    return f"{pc(conn)}-rf-{secrets.token_hex(6)}"


def remote_first(conn, method, path, *, op_id, json_bytes=None, data=None, ctype=None, query=None, blob=False):
    """로컬 쓰기 **전에** 서버에 먼저 쓴다 → `Remote`. 망을 부르지 않는 갈래가 셋이다 — 호출자 연결이 트랜잭션
    안(로컬 잠금을 쥔 채 망을 기다리지 않는다), 거절·갱신 필요·떠남 표시, 끊김 표시. 기다림 상한은 JSON
    `JSON_TIMEOUT`, 본문(`blob`) `BLOB_TIMEOUT` 이다. 성공하면 끊김 표시를 지우고 스레드를 깨운다(쌓인 보낼 칸을
    곧바로). `api` 를 부를 때 트랜잭션 밖이므로 `mark_down`·`mark_up` 의 커밋이 호출자의 일을 깨지 않는다."""
    if conn.in_transaction:
        return Remote(False, 0, None, "in_tx", op_id)
    st = setting(conn, "team.state") or "ok"
    if st in ("refused", "upgrade", "left"):
        return Remote(False, 0, None, "refused", op_id)
    if not can_talk(conn):
        return Remote(False, 0, None, "down", op_id)
    code, body, h = api(conn, method, path, json_bytes=json_bytes, data=data, ctype=ctype, query=query,
                        timeout=BLOB_TIMEOUT if blob else JSON_TIMEOUT)
    if 200 <= code < 300:
        mark_up(conn)
        wake()
        return Remote(True, code, body, "", op_id)
    return Remote(False, code, body, on_http_fail(conn, code, body, h), op_id)


def _repo_keys(tags):
    """태그열의 `repo:<키>` 키 전부(나온 차례, 빈 키와 「저장소 없음」 표지 `repo:none` 은 건너뛴다)."""
    import repos  # 함수 안 — 맨 위는 뿌리 모듈만
    out = []
    for tag in (tags or "").split(","):
        tag = tag.strip()
        if tag.startswith(repos.REPO_TAG_PREFIX):
            key = tag[len(repos.REPO_TAG_PREFIX):].strip()
            if key and not repos.reserved_key(key) and key not in out:
                out.append(key)
    return out


def _team_repo(conn, key):
    """켜진 팀 레포이고 ㄴ 부딪힘(같은 키·다른 GitHub)이 남지 않은 키인가."""
    return bool(key) and conn.execute(
        "SELECT 1 FROM repo WHERE key=? AND team=1 AND enabled=1 AND NOT EXISTS"
        " (SELECT 1 FROM team_conflict WHERE kind='repo' AND key=? AND rule='ㄴ')", (key, key)).fetchone() is not None


def _team_projects(conn, project_ids):
    """`project_ids` 가운데 팀 프로젝트(`project.team=1`)의 id(나온 차례). 정수가 아닌 값은 건너뛴다."""
    out = []
    for p in project_ids or ():
        try:
            pid = int(p)
        except (TypeError, ValueError):
            continue
        if pid not in out and conn.execute("SELECT 1 FROM project WHERE id=? AND team=1", (pid,)).fetchone():
            out.append(pid)
    return out


def _team_parent(conn, parent_id):
    try:
        return parent_id is not None and teamrange.is_team_id(conn, "issue", int(parent_id))
    except (TypeError, ValueError):
        return False


def judge(conn, tags, project_ids, parent_id, *, kind="normal"):
    """팀 판정의 유일한 함수(spec 3.6) → 팀 이슈로 만들까. 합류하지 않았거나 이슈가 아닌 행(`tracker.HIDDEN_KINDS` —
    인박스 조각, 일반 대화)이면 거짓.
    참인 것은 셋 — 첫 `repo:` 키(`repos.tag_repo`)가 켜진 팀 레포(ㄴ 부딪힘 없음), 묶을 프로젝트 가운데 팀 프로젝트,
    부모가 팀 번호대. 조수·임시 조수(`secretary_ledger.TAG`·`TEMP_TAG`)는 그 관제소의 것이라 다른 조건과 상관없이 거짓이다
    (#20243 갈림길 2 — 팀 저장소 태그를 달아도 팀 서버에 가지 않는다)."""
    import repos  # 함수 안 — 맨 위는 뿌리 모듈만
    if kind in tracker.HIDDEN_KINDS:
        return False
    if {secretary_ledger.TAG, secretary_ledger.TEMP_TAG} & {t.strip() for t in (tags or "").split(",")}:
        return False
    if not teamrange.joined(conn):
        return False
    if _team_repo(conn, repos.tag_repo(tags)):
        return True
    if _team_projects(conn, project_ids):
        return True
    return _team_parent(conn, parent_id)


def inherit(conn, parent_id, tags, project_ids, assignee):
    """부모가 팀 번호대이면 잇는다 → `(tags, project_ids, assignee)`. 자식에게 팀 레포 태그도 팀 프로젝트도 없으면
    부모의 팀 레포 태그(`repo:<키>` 가운데 팀 레포)와 팀 프로젝트를 더한다 — 후속·쪼갬이 팀 밖으로 떨어지지 않게.
    `assignee is None` 이면 부모의 담당. 부모가 팀이 아니면 받은 값 그대로."""
    project_ids = list(project_ids or ())
    if not _team_parent(conn, parent_id):
        return tags, project_ids, assignee
    parent = conn.execute("SELECT tags, assignee FROM issue WHERE id=?", (int(parent_id),)).fetchone()
    if parent is None:
        return tags, project_ids, assignee
    if not any(_team_repo(conn, k) for k in _repo_keys(tags)) and not _team_projects(conn, project_ids):
        import repos  # 함수 안 — 맨 위는 뿌리 모듈만
        extra = [f"{repos.REPO_TAG_PREFIX}{k}" for k in _repo_keys(parent["tags"]) if _team_repo(conn, k)]
        if extra:
            tags = tracker.norm_tags(",".join([tags or ""] + extra))
        own = conn.execute("SELECT ip.project_id FROM issue_project ip JOIN project p ON p.id=ip.project_id"
                           " WHERE ip.issue_id=? AND p.team=1 ORDER BY ip.rowid", (int(parent_id),)).fetchall()
        project_ids += [r[0] for r in own if r[0] not in project_ids]
    if assignee is None:
        assignee = parent["assignee"]
    return tags, project_ids, assignee


@dataclasses.dataclass
class Created:
    """서버가 팀 이슈를 만들었다 — `row` 는 응답의 이슈 행(서버 번호)."""
    row: dict


@dataclasses.dataclass
class Pending:
    """서버에 못 만들었다 — 개인 번호로 만들고 `team_pending` 에 이 `op_id`·본문(보낸 바이트 그대로)을 적는다."""
    op_id: str
    body: str


@dataclasses.dataclass
class NotTeam:
    """서버가 팀 이슈로 받지 않았다(`422 not_team`, `strict` 면 다른 거절도) — 개인으로 둔다. `message` 는 서버의 까닭, `error` 는 그 이름."""
    message: str
    error: str = "not_team"


def _dumps(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def wire_src(kind, detail):
    """팀 서버로 보내는 출처 `{"kind", "detail"}` — 출처를 서버에 싣는 **모든 자리**(이슈 만들기 본문·로그·결정에 묶인
    로그)가 이것을 지난다(최종 리뷰 I1). 갈래는 그대로 가고, detail 은 라벨(`cli` 이름·`web` 라우트·`batch` 잡 이름 등)
    만 간다. 사각 갈래(`tracker.SRC_BLIND` — `session`·`direct`)의 detail, 그리고 어느 갈래든 `tracker._caller_detail`
    꼴(`tracker 직접 호출 <파일>:<줄> · cwd <경로>`)이나 이 기계의 홈 경로가 든 detail 은 빈 글로 보낸다 — 팀원 모두가
    읽는 서버에 이 기계의 파일 경로·작업 디렉터리를 남기지 않는다. 로컬 사본은 서버 행을 받아 맞춘다."""
    kind = kind or "direct"
    detail = detail or ""
    home = os.path.expanduser("~")
    if (kind in tracker.SRC_BLIND or detail.startswith("tracker 직접 호출") or " · cwd " in detail
            or (home not in ("", "/", "~") and home in detail)):
        detail = ""
    return {"kind": kind, "detail": detail}


def create_body(conn, fields, project_ids, src, *, op_id):
    """팀 이슈 만들기 `POST /issues` 의 본문 바이트. 부모가 개인 번호면 `parent_id` 는 `null`(작성자 판단 9 — 서버는
    팀 번호만 받는다), 프로젝트는 팀 프로젝트의 키만 싣는다(개인 프로젝트 연결은 로컬에만 둔다). 출처는 `wire_src`."""
    fields = dict(fields)
    if fields.get("tags"):
        fields["tags"] = tracker.split_driver_tag(fields["tags"])[0]
    if fields.get("parent_id") is not None and not _team_parent(conn, fields["parent_id"]):
        fields["parent_id"] = None
    keys = [conn.execute("SELECT key FROM project WHERE id=?", (pid,)).fetchone()[0]
            for pid in _team_projects(conn, project_ids)]
    return _dumps({"op_id": op_id, "fields": fields, "projects": keys, "src": wire_src(src[0], src[1])})


def create_remote(conn, fields, project_ids, src, *, strict=False):
    """팀 이슈를 서버에 먼저 만든다 → `Created`·`Pending`·`NotTeam`. `fields` 는 서버 이슈 칸 사전, `src` 는
    `(kind, detail)`. 2xx 면 `Created`, `422 not_team` 이면 `NotTeam`(로그는 만든 뒤 부르는 쪽이 남긴다), 그 밖은
    모두 `Pending`(같은 `op_id`·같은 바이트로 다시 보내면 서버가 처음 응답을 돌려준다 — 팀 이슈가 둘 생기지 않는다).
    `strict` 면 다시 보내도 같을 거절(`on_http_fail` 의 `"http"` — 올리기가 `held` 로 막을 것)도 `NotTeam` 이다."""
    op = new_op_id(conn)
    body = create_body(conn, fields, project_ids, src, op_id=op)
    r = remote_first(conn, "POST", "/issues", op_id=op, json_bytes=body)
    if r.ok and isinstance(r.body, dict) and isinstance(r.body.get("issue"), dict):
        return Created(r.body["issue"])
    said = r.body if isinstance(r.body, dict) else {}
    if r.code == 422 and said.get("error") == "not_team":
        return NotTeam(str(said.get("message") or ""))
    if strict and r.reason == "http":
        return NotTeam(str(said.get("message") or f"HTTP {r.code}"), str(said.get("error") or ""))
    return Pending(op, body.decode("utf-8"))


def send_first(conn, entity, values):
    """결정·리포트·첨부의 서버 먼저 → `(Remote, Request)`. 요청은 `teampush.build_request`(요청 짓기의 유일한 자리)가
    `values`(넣으려는 값의 사전)로 짓고, `op_id` 는 `new_op_id`."""
    import teampush  # 함수 안 — teampush 가 이 모듈을 맨 위에서 싣는다
    op = new_op_id(conn)
    req = teampush.build_request(conn, entity, values, op_id=op)
    r = remote_first(conn, req.method, req.path, op_id=op, json_bytes=req.json_bytes, data=req.data, ctype=req.ctype,
                     query=req.query, blob=req.blob)
    return r, req


def frozen(r, req):
    """서버 먼저가 실패한 쓰기의 얼린 값 `(op_id, body)` — 임시 행의 보낼 칸 줄에 적는다(`freeze`). JSON 요청은 보낸
    바이트 그대로, 본문 요청(리포트·첨부)은 쿼리의 JSON 이다(본문 바이트는 디스크에서 같은 것을 다시 읽는다)."""
    if req.json_bytes is not None:
        return r.op_id, req.json_bytes.decode("utf-8")
    return r.op_id, _dumps(req.query or {}).decode("utf-8")


def freeze(conn, entity, row_id, got):
    """임시 행의 보낼 칸 줄(트리거가 방금 쓴 것)에 서버 먼저의 `op_id`·본문을 적는다 — 커밋하지 않는다(행 넣기와 한
    커밋). 응답만 잃었으면 보내기가 같은 `op_id`·같은 본문으로 다시 보내 서버가 처음 응답을 돌려준다(중복 없음)."""
    if got is None:
        return
    conn.execute("UPDATE sync_outbox SET op_id=?, body=? WHERE entity=? AND row_id=? AND state='pending' AND op_id=''",
                 (got[0], got[1], entity, row_id))


def hold_refused(conn, entity, row_id, r):
    """서버 먼저의 거절이 다시 보내도 같을 것(`"http"`)이면 임시 행의 보낼 칸 줄을 곧바로 막는다 — 보내기(`teampush.send_row`)가 다음
    바퀴에 같은 답을 받고 할 일을 앞당긴다. 부른 쪽이 그 자리에서 「저절로 간다」와 「안 간다」를 가를 수 있다(이슈 #20110)."""
    if r.reason != "http":
        return
    line = conn.execute("SELECT * FROM sync_outbox WHERE entity=? AND row_id=? AND op_id=? AND state='pending'",
                        (entity, row_id, r.op_id)).fetchone()
    if line is not None:
        import teampush  # 함수 안 — teampush 가 이 모듈을 맨 위에서 싣는다
        teampush.hold_answer(conn, line, [line["id"]], r.code, r.body)


def _apply_ctx(conn):
    import teamapply  # 함수 안 — 맨 위는 뿌리 모듈만
    return teamapply.Ctx(ranges=teamrange.ranges_of(conn) or {}, me=login(conn), after=[])


def apply_decision_created(conn, iid, log_id, req, body):
    """서버가 만든 결정을 넣는다 → 서버 결정 id, 응답 꼴이 틀렸거나 그새 팀을 떠났으면 None(아무것도 바꾸지 않는다). 임시 로그를
    `log_text` 로 실어 갔으면 응답의 로그로 바꿔 달고 그 로그의 보낼 칸 줄을 지운다(표지 안이라 트리거가 꺼져 있다)."""
    import teamapply
    import teampush
    import teamschema
    sent_text = "log_text" in json.loads(req.json_bytes)
    ctx = _apply_ctx(conn)
    try:
        dec = body["decision"]
        did = int(dec["id"])
        log = body.get("log")
        with teamschema.applying(conn, "decision"):
            refuse_if_left(conn)
            if sent_text and log_id is not None and isinstance(log, dict):
                teampush.renumber_log(conn, iid, log_id, log)
                conn.execute("DELETE FROM sync_outbox WHERE entity='log' AND row_id=? AND state<>'done'",
                             (int(log["id"]),))
            teamapply.apply_decision_row(conn, dec, ctx)
    except (KeyError, TypeError, ValueError, Left):
        return None
    teamapply.run_after(conn, ctx)
    return did


def apply_report_created(conn, iid, body):
    """서버가 만든 리포트의 메타와 할 일을 넣는다 → `(rid, sha256)`, 응답 꼴이 틀렸거나 그새 팀을 떠났으면 None. 본문은 부르는 쪽이
    커밋 뒤 디스크에 쓴다(`body_written`). 임시 길(`tracker.add_report`)과 같은 `report` 사건을 한 번 쓴다 — 「최근」과
    브리핑의 리포트 수가 그 사건을 센다."""
    import teamapply
    import teamschema
    ctx = _apply_ctx(conn)
    try:
        rep = body["report"]
        rid = int(rep["id"])
        with teamschema.applying(conn, "report"):
            refuse_if_left(conn)
            teamapply.apply_report_meta(conn, rep, ctx)
            for t in body.get("todos") or ():
                teamapply.apply_todo_row(conn, t, ctx)
            tracker._event(conn, "report", int(rep["issue_id"]), "", rep.get("title") or "결과 리포트")
    except (KeyError, TypeError, ValueError, Left):
        return None
    teamapply.run_after(conn, ctx)
    return rid, rep.get("sha256") or ""


def apply_file_created(conn, iid, body):
    """서버가 만든 첨부의 메타를 넣는다 → `(fid, sha256)`, 응답 꼴이 틀렸거나 그새 팀을 떠났으면 None."""
    import teamapply
    import teamschema
    ctx = _apply_ctx(conn)
    try:
        row = body["file"]
        fid = int(row["id"])
        with teamschema.applying(conn, "file"):
            refuse_if_left(conn)
            teamapply.apply_file_meta(conn, row, ctx)
    except (KeyError, TypeError, ValueError, Left):
        return None
    teamapply.run_after(conn, ctx)
    return fid, row.get("sha256") or ""


def body_written(conn, kind, rid, iid, sha, ok):
    """서버 먼저로 만든 리포트·첨부의 본문을 디스크에 쓴 뒤. 썼으면 내려받기 줄을 걷고, 못 썼으면 행은 **지우지 않고**
    (서버에 이미 있다 — spec 3.3 끝) 내려받기 줄을 `wait` 로 세운다(넣기가 `lazy` 로 먼저 세웠어도 덮는다). 커밋한다."""
    import teampush
    if ok:
        with conn:
            conn.execute("DELETE FROM team_fetch WHERE kind=? AND id=?", (kind, rid))
    else:
        teampush._queue_fetch(conn, kind, rid, iid, sha)


def judge_issue(conn, iid):
    """이슈 행의 지금 값으로 `judge` — 태그·프로젝트 연결·부모·kind. 없는 이슈는 거짓."""
    row = conn.execute("SELECT tags, parent_id, kind FROM issue WHERE id=?", (iid,)).fetchone()
    if row is None:
        return False
    pids = [r[0] for r in conn.execute("SELECT project_id FROM issue_project WHERE issue_id=?", (iid,))]
    return judge(conn, row["tags"], pids, row["parent_id"], kind=row["kind"])


def note_gained(conn, iid, was):
    """개인 이슈가 고치기로 팀 조건을 새로 얻었으면(`was` 거짓, 지금 참) 로그 「팀 조건이 됐다 — 올리려면 팀으로
    올리기」 한 줄(spec 3.6 「쌓인 개인 이슈 올리기」). 그 이슈에 같은 줄이 이미 있으면 쓰지 않는다. 알림은 없다.
    로그는 개인 이슈라 로컬에만 남는다. 커밋하므로 트랜잭션 밖에서 부른다. 썼으면 참."""
    if was or teamrange.is_team_id(conn, "issue", iid) or not judge_issue(conn, iid):
        return False
    if conn.execute("SELECT 1 FROM issue_log WHERE issue_id=? AND text=? LIMIT 1", (iid, GAINED_LOG)).fetchone():
        return False
    tracker.add_log(conn, iid, GAINED_LOG, src=("sync", ""))
    return True


def on_idea_promoted(conn, iid):
    """인박스 조각이 이슈가 된 뒤(`tracker.promote` 가 커밋한 뒤) — 팀 조건이면 「만들 때부터 팀」 몫으로 보아 사람
    확인 없이 올라가게 `team_pending` 에 `wait` 줄을 넣고 스레드를 깨운다(spec 3.6 인박스 조각 · 계획 8절 갈림 ⑥).
    본문은 지금 칸으로 짓고 `promoted_from` = 옛 번호를 싣는다. 이미 줄이 있으면 그대로. 넣었으면 참. 커밋한다."""
    if teamrange.is_team_id(conn, "issue", iid) or not judge_issue(conn, iid):
        return False
    import teampromote  # 함수 안 — teampromote 가 이 모듈을 맨 위에서 싣는다
    op = new_op_id(conn)
    body = teampromote._create_body(conn, iid, op_id=op, promoted_from=iid)
    with conn:
        cur = conn.execute("INSERT OR IGNORE INTO team_pending(issue_id, at, op_id, body, state)"
                           " VALUES(?, ?, ?, ?, 'wait')", (iid, now_str(), op, body))
    wake()
    return cur.rowcount > 0


# ── team-sync 스레드(작업 5) ──────────────────────────────────────────

_WAKE = threading.Event()       # 기다림을 끊는다 — 콘솔 안의 쓰기 뒤
_SYNC_NOW = threading.Event()   # 「지금 맞추기」 — 다음 바퀴가 받기 주기를 기다리지 않는다


def wake():
    """스레드의 기다림을 끊는다 — 콘솔 POST 요청 끝에서 부른다(보낼 칸 줄이 생겼을 수 있다)."""
    _WAKE.set()


def request_sync():
    """「지금 맞추기」 — 표지를 세우고 깨운다. 다음 바퀴가 곧바로 받는다."""
    _SYNC_NOW.set()
    _WAKE.set()


def probe_me(conn, *, now=None):
    """거절(`refused`·`upgrade`) 뒤 풀렸는지 `GET /me` 한 번으로 본다 → 풀렸나(작업 11, spec 3.8).

    부르기 **전에** `team.recheck_at` 을 지금 + `RECHECK_SEC` 로 옮긴다 — 성공·실패·예외 모두 다음 확인은 10분 뒤다
    (안 옮기면 `run_cycle` 이 2초마다 부른다). 200 이고 사람이 `team.login` 과 같으면 `state='ok'`·끊김 표시 지우기·
    `wake()`. 410 `epoch_changed` 도 토큰은 받은 것이라 풀고, 세대 바뀜은 `on_http_fail` 이 다시 받기 표시로 남긴다.
    401·426 은 `on_refused`(그 코드의 상태로). 200 인데 다른 사람이면(토큰 파일에 남의 토큰) 풀지 않는다 — 이 PC 의
    보낼 칸이 남의 이름으로 가지 않게. 판이 아직 서버가 받는 폭 밖이면(`me.version.ok` 거짓 — `me` 는 판 문 밖이라 늘
    200 이다) 풀지 않는다(판 D 작업 4). 못 닿음·5xx 는 상태를 그대로 둔다(끊김 표시를 세우지 않는다)."""
    set_setting(conn, "team.recheck_at", plus(now, RECHECK_SEC))
    code, body, h = api(conn, "GET", "/me", timeout=JSON_TIMEOUT)
    if (code == 200 and isinstance(body, dict) and isinstance(body.get("version"), dict)
            and body["version"].get("ok") is False):
        on_refused(conn, 426, now=now)
        return False
    err = body.get("error", "") if isinstance(body, dict) else ""
    if code == 200 and isinstance(body, dict):
        if not body.get("login") or body.get("login") != login(conn):
            return False
    elif code == 410 and err == "epoch_changed":
        on_http_fail(conn, code, body, h, now=now)
    else:
        if code in (401, 426):
            on_refused(conn, code, now=now)
        return False
    set_setting(conn, "team.state", "ok")
    mark_up(conn)
    wake()
    return True


def recheck_now(conn):
    """거절 뒤 다음 `GET /me` 확인을 곧바로 — `team.recheck_at` 을 지운다(`watchdog team check`·`join` 이 부른다).
    콘솔 스레드의 다음 바퀴(`POLL_SEC` 안)가 본다. 커밋한다."""
    _clear(conn, "team.recheck_at")


def _due(conn, key, now):
    """설정 `key` 의 시각이 비었거나 지났나."""
    at = setting(conn, key)
    return not at or at <= now_str(now)


def _due_pull(conn, now):
    """마지막 받기에서 `PULL_EVERY` 초가 지났나(받은 적이 없으면 참)."""
    last = setting(conn, "team.last_pull")
    return not last or plus(last, PULL_EVERY) <= now_str(now)


def run_cycle(conn, *, now=None):
    """스레드 한 바퀴의 몸통(`_cycle`)과 그 뒤의 데우기 — 합류했으면(`left`·`copy` 여도, CLI 로 떠나거나 합류한 것을 콘솔이 안다) 팀 값 사본의
    지문이 바뀌었는지 보고 값에 기댄 캐시를 다시 데운다(`teamset.warm_if_changed`, 이슈 #20575). 반환은 `_cycle` 그대로다."""
    out = _cycle(conn, now=now)
    if out != "off":
        try:
            import teamset
            teamset.warm_if_changed(conn)
        except Exception:                                   # noqa: BLE001 — 캐시 데우기가 받기 고리를 죽이지 않는다
            traceback.print_exc()
    return out


def _cycle(conn, *, now=None):
    """스레드 한 바퀴 → `"off"`(합류 안 함)·`"left"`·`"copy"`(사본 DB)·`"refused"`·`"upgrade"`·`"resync"`·`"down"`·`"stopped"`(이번
    보내기가 410·거절·끊김을 만났다)·`"ok"`. 시험과 e2e 드라이버가 직접 부른다. 다시 받기 표시를 보내기보다 먼저
    본다 — `push_once` 의 0 은 까닭을 말하지 않는다. 끊김 동안은 망을 한 번도 부르지 않는다."""
    import teampromote  # 함수 안 — 맨 위는 뿌리 모듈만(위 머리말)
    import teampull
    import teampush
    if not teamrange.joined(conn):
        return "off"
    st = setting(conn, "team.state") or "ok"
    if st == "left":
        return "left"
    if is_copy(conn):
        return "copy"
    if st in ("refused", "upgrade"):
        if not (_due(conn, "team.recheck_at", now) and probe_me(conn, now=now)):
            return st                                       # 풀리면 이 바퀴에서 곧바로 쌓인 보낼 칸을 보낸다
    if setting(conn, "team.resync") == "1":
        if can_talk(conn, now):
            teampull.resync(conn, now=now)
        return "resync"
    if not can_talk(conn, now):
        return "down"
    pushed = teampush.push_once(conn, now=now)
    if setting(conn, "team.resync") == "1" or not can_talk(conn, now):
        return "stopped"
    raised = teampromote.auto_pending(conn)              # 못 닿아 개인 번호로 만든 팀 이슈·조각 올리기(작업 6d)
    raised += teampromote.rescan_recent(conn, now=now)   # 갓 봉한 옛 번호에 늦게 들어온 기록(이슈 #20080 spec 5.5)
    if setting(conn, "team.resync") == "1" or not can_talk(conn, now):
        return "stopped"
    if pushed or raised or _SYNC_NOW.is_set() or _due_pull(conn, now):
        _SYNC_NOW.clear()
        teampull.pull_once(conn, now=now)
        if can_talk(conn, now) and setting(conn, "team.resync") != "1":
            teampull.fill_log_by(conn, now=now)         # 옛 줄의 쓴 사람 한 번 채우기(이슈 #20519) — 다 채웠으면 아무것도 안 한다
    if can_talk(conn, now) and setting(conn, "team.resync") != "1":
        import teamset
        if not teamset.api_state(conn) and _due(conn, "team.cs_fill_at", now):
            set_setting(conn, "team.cs_fill_at", plus(now, CS_FILL_RETRY))
            fill_team_values(conn)                     # 새 콘솔의 첫 바퀴 — 끝점을 아는지와 걸린 값을 한 번 묻는다(이슈 #20575)
    if can_talk(conn, now) and setting(conn, "team.resync") != "1":
        teampull.fetch_due(conn, now=now)
    if can_talk(conn, now) and setting(conn, "team.resync") != "1":
        import teamjobs
        teamjobs.refresh_live(conn, now=now)            # 도는 중·대기 팀 작업의 끝남을 1분 안에(이슈 #20427)
    return "ok"


def _loop(stop=None):
    """스레드 몸통 — 자기 연결 하나로 `run_cycle` → `_WAKE.wait(POLL_SEC)` → `_WAKE.clear()`. 한 바퀴의 예외는
    `traceback` 으로 남기고 죽지 않는다(`console._local_queue_loop` 와 같은 꼴)."""
    conn = None
    while stop is None or not stop.is_set():
        try:
            if conn is None:
                conn = tracker.connect()
            run_cycle(conn)
        except Exception:                                   # noqa: BLE001 — 고리는 죽지 않는다
            traceback.print_exc()
            try:
                if conn is not None and conn.in_transaction:
                    conn.rollback()                         # 열린 트랜잭션이 다음 바퀴의 쓰기를 막지 않게
            except Exception:                               # noqa: BLE001
                traceback.print_exc()
        _WAKE.wait(POLL_SEC)
        _WAKE.clear()
    if conn is not None:
        conn.close()


def start_thread(stop=None):
    """`team-sync` 데몬 스레드를 띄운다 — 합류하지 않았어도 띄운다(`run_cycle` 이 `"off"` 로 돌다 합류 뒤 곧바로 붙는다).
    `stop` 은 시험이 고리를 끝낼 `threading.Event`."""
    th = threading.Thread(target=_loop, kwargs={"stop": stop}, name="team-sync", daemon=True)
    th.start()
    return th


# ── 담당 규칙(작업 8, spec 3.9) ───────────────────────────────────────

# 사람 발사 표지 — 상태와 판정은 `tracker` 의 스레드 지역 자리(출처 `_src` 옆)에 산다. 입구를 감싸는 장식
# (`tracker.manual_entry`)이 합류 안 한 콘솔에서 이 모듈을 싣지 않게 하려는 것이다. 여기 이름은 그 셋을 그대로 잇는다.
manual_launch = tracker.manual_launch
in_manual = tracker.in_manual
carry_manual = tracker.carry_manual


@contextlib.contextmanager
def _conn(conn):
    """받은 연결이면 그대로, 없으면 `tracker.connect()` 를 열고 닫는다."""
    if conn is not None:
        yield conn
        return
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


def _personal_github(conn, key):
    """ㄴ 부딪힘의 이 PC 개인 레포 GitHub — 로컬 `repo` 행의 값(없으면 '?')."""
    r = conn.execute("SELECT github FROM repo WHERE key=?", (key,)).fetchone()
    return (r[0] if r is not None else "") or "?"


def launch_gate(iid, *, conn=None):
    """세션 발사·이어 깨우기의 담당 문턱(spec 3.9) → 빈 값이면 통과, 아니면 거절 사유(`refused:` 는 부르는 쪽이 붙인다).

    판정은 `launch_check`, 넘겨받기 쓰기는 `take_over` 다 — 여기는 둘을 잇달아 부른다(판정이 통과하고 넘겨받기가
    필요하면 곧바로 쓴다). 발사 결과를 보고 쓰는 쪽(`dispatch.run_claude`·`resume_claude`)은 둘을 갈라 부른다
    (이월 결함 7).

    `conn` 을 받으면 그 연결에서 **커밋하지 않는다** — 부르는 쪽이 트랜잭션을 쥐고 있을 수 있다(`coord._call_locked`).
    없으면 스스로 연 연결에서 커밋한다."""
    why, old = launch_check(iid, conn=conn)
    if not why and old is not None:
        take_over(iid, old, conn=conn)
    return why


def launch_check(iid, *, conn=None):
    """`launch_gate` 의 판정 몫(이월 결함 7) → (거절 사유, 넘겨받을 옛 담당). 통과면 ("", None), 넘겨받기가 필요하면
    ("", <옛 담당 — 없었으면 "">). 아무것도 쓰지 않는다.

    팀 번호대가 아니면 통과. 떠난 콘솔(`is_left`)이면 사람 발사도 `teamschema.READONLY_MSG` 로 거절한다. 그 이슈의 `repo:` 키가 ㄴ 부딪힘(같은 키·다른 GitHub)이면 사람 발사도 거절한다(판 E 3.6).
    담당이 나면 통과, 사람 발사 표지 안이면 넘겨받기가 필요한 통과, 그 밖에는 「담당이 아니다(담당 <아이디 또는
    없음>)」. 사람 발사 표지(`in_manual`)는 여기서만 읽는다 — 쓰는 때에는 표지가 이미 내려갔을 수 있다. 로컬 칸만
    본다 — 망을 부르지 않는다(3.11)."""
    import repos  # 함수 안 — 맨 위는 뿌리 모듈만
    import teamschema
    with _conn(conn) as c:
        if iid is None or not teamrange.is_team_id(c, "issue", iid):
            return "", None
        row = tracker.get(c, iid)
        if row is None:
            return "", None
        if is_left(c):
            return teamschema.READONLY_MSG, None  # 떠난 콘솔의 팀 사본은 읽기 전용 — 사람 발사도 넘겨받지 못한다
        key = repos.tag_repo(row["tags"])
        hit = key and c.execute("SELECT detail FROM team_conflict WHERE kind='repo' AND key=? AND rule='ㄴ'",
                                (key,)).fetchone()
        if hit:
            return f"팀 레포 {key} 가 이 PC 의 개인 레포 {_personal_github(c, key)} 와 키가 같다", None
        me = login(c)
        if me and row["assignee"] == me:
            return "", None
        if in_manual() and me:
            return "", row["assignee"] or ""
        return f"담당이 아니다(담당 {row['assignee'] or '없음'})", None


def take_over(iid, old, *, conn=None):
    """넘겨받기 쓰기 — 지금 담당이 아직 `old` 일 때만 assignee=나 + (`old` 가 비지 않았으면) 「담당을 <old> 에서
    넘겨받았다」 로그. 행을 다시 읽어 판정 뒤 누가 담당을 바꿨으면 손대지 않는다. 두 쓰기는 트리거가 보낼 칸에
    싣는다. `conn` 을 받으면 커밋하지 않는다. 바꿨으면 True."""
    with _conn(conn) as c:
        row = tracker.get(c, iid)
        me = login(c)
        if row is None or not me or (row["assignee"] or "") != (old or ""):
            return False
        own = conn is None
        tracker.update(c, iid, assignee=me, commit=own)          # 트리거 → 보낼 칸
        if old:
            tracker.add_log(c, iid, f"담당을 {old} 에서 넘겨받았다", commit=own)
        return True


def is_left(conn):
    """팀을 떠난 콘솔인가(`team.state='left'`) — 번호대는 남지만 팀 사본은 읽기 전용이라 팀 이슈는 내 담당이 아니다."""
    return setting(conn, "team.state") == "left"


class Left(Exception):
    """서버 응답을 넣으려는데 그새 팀을 떠났다(`team.state='left'`) — `applying` 이 되돌린다."""


def refuse_if_left(conn):
    """서버 응답을 팀 번호대 행으로 넣는 `teamschema.applying` 몸통의 **첫 줄**에서 부른다 — 떠났으면 `Left`.
    쓰기 잠금(`BEGIN IMMEDIATE`)을 쥔 뒤 다시 읽어야 한다: 요청이 날아가는 동안 `leave --purge` 가 끝났으면 그 응답이
    지운 행을 되살린다. 떠나기는 `team.state` 를 먼저 커밋하고 지우므로 여기서 보이면 넣지 않는다(판 5 결함 3·리뷰)."""
    if is_left(conn):
        raise Left()


def mine_clause(conn, col):
    """자동 일의 고르는 조회에 더할 SQL 조건 — `col`(이슈 번호 열)이 팀 번호대가 아니거나 담당이 나(`team.login`)인
    행만 남긴다(spec 3.9 「자동 일은 내 담당만」). 담당이 빈 팀 이슈는 어느 PC 도 고르지 않는다. 합류 안 했으면 `"1"`.
    떠난 콘솔(`is_left`)이면 팀 번호대를 통째로 뺀다 — 읽기 전용 사본에 자동 일이 쓰면 트리거가 그 회차를 끊는다.
    `col` 은 부르는 쪽 코드의 상수다(사람 값을 넣지 않는다)."""
    ranges = teamrange.ranges_of(conn)
    if ranges is None or "issue" not in ranges:
        return "1"
    a, b = (int(v) for v in ranges["issue"])
    if is_left(conn):
        return f"NOT ({col} BETWEEN {a} AND {b})"
    return (f"(NOT ({col} BETWEEN {a} AND {b}) OR EXISTS (SELECT 1 FROM issue_task mi WHERE mi.id={col}"
            f" AND mi.assignee<>'' AND mi.assignee=(SELECT value FROM setting WHERE key='team.login')))")


def auto_clause(conn, col):
    """배치가 제 판단으로 이슈를 고르는 조회의 SQL 조건(이슈 #20690) — `mine_clause` 에 설정 「팀 이슈 자동 발사」(`launch.team_auto`)를
    더한다. 꺼진 PC 에서는 팀 번호대를 통째로 뺀다. 합류 안 했으면 `"1"`.

    같은 팀 계정으로 PC 둘이 붙으면 `mine_clause` 는 둘에게 같은 답을 내, 두 PC 가 같은 이슈를 분류하고 같은 물음을 두 번 묻는다.
    `auto_here` 와 달리 저장소가 이 PC 에 묶였는지는 보지 않는다 — 분류와 물음에는 저장소가 필요 없고, 보면 어느 PC 에도 안 묶인
    이슈를 아무도 분류하지 않게 된다. 사람 답을 옮기거나 결정을 확정하는 길에는 쓰지 않는다 — 그 PC 하나뿐이면 답이 묻힌다."""
    ranges = teamrange.ranges_of(conn)
    if ranges is None or "issue" not in ranges:
        return "1"
    import defaults  # 함수 안 — `auto_here` 와 같은 까닭
    if defaults.get(conn, "launch.team_auto"):
        return mine_clause(conn, col)
    a, b = (int(v) for v in ranges["issue"])
    return f"NOT ({col} BETWEEN {a} AND {b})"


def auto_here(conn, iid):
    """이 PC 의 자동 길(승인 대기열·자리 재개·계정 여유 재개)이 이 이슈를 골라도 되나(이슈 #20524). 팀 번호대가 아니면 참이다.

    같은 팀 계정으로 PC 둘이 붙으면 `mine_clause` 는 둘에게 같은 답을 낸다 — 그래서 PC 마다 가르는 것을 여기 더한다. 설정
    「팀 이슈 자동 발사」(`launch.team_auto`)가 꺼졌으면 거짓이다(둘 다 저장소가 묶인 PC 의 이중 발사를 막는 자리). 켜졌어도 이슈
    저장소가 정해졌는데 이 PC 에 안 묶였으면 거짓이다 — 골라 봐야 「이 실행기에 <키> 저장소가 없다」로 거절하고, 그 줄과 「사람이
    띄울 판」 표식이 팀 이슈 기록으로 다른 PC 에 건너간다(12-14~17 노트북 시험 관제소, 이슈 #20468). 저장소가 안 정해졌거나
    「저장소 없음」이면 어느 PC 에서나 같은 길이라 가르지 않는다."""
    if not teamrange.is_team_id(conn, "issue", iid):
        return True
    import defaults  # 함수 안 — defaults 가 tracker 를 싣고 이 모듈은 합류 때만 실린다
    import repos
    if not defaults.get(conn, "launch.team_auto"):
        return False
    key = repos.repo_key_for(conn, iid)
    if not key or key == repos.NO_REPO:
        return True
    r = conn.execute("SELECT local_path FROM executor_repo WHERE executor_id='local' AND repo_key=?", (key,)).fetchone()
    return bool(r and (r[0] or "").strip())


def unassigned_clause(conn, col):
    """`mine_clause` 가 빼는 것 가운데 **담당이 빈 팀 이슈**만 남기는 SQL 조건(이슈 #20113) — 자동 깨우기가 그 대기자를 조용히
    빼지 않고 「담당이 비어 안 뜬다」로 남기게 고르는 자리다. 고르기만 하고 띄우지 않는다(spec 3.9 「자동 일은 내 담당만」 그대로).
    합류 안 했거나 떠난 콘솔(`is_left` — 읽기 전용 사본에 로그를 쓰면 트리거가 끊는다)이면 `"0"`. `col` 은 부르는 쪽 코드의 상수다."""
    ranges = teamrange.ranges_of(conn)
    if ranges is None or "issue" not in ranges or is_left(conn):
        return "0"
    a, b = (int(v) for v in ranges["issue"])
    return (f"({col} BETWEEN {a} AND {b} AND EXISTS (SELECT 1 FROM issue_task ui WHERE ui.id={col}"
            f" AND COALESCE(ui.assignee, '')=''))")


def is_unassigned(conn, iid):
    """`unassigned_clause` 와 같은 판정의 파이썬 꼴 — 담당이 빈 팀 이슈인가(떠난 콘솔이면 거짓)."""
    if not teamrange.is_team_id(conn, "issue", iid) or is_left(conn):
        return False
    r = conn.execute("SELECT assignee FROM issue WHERE id=?", (iid,)).fetchone()
    return r is not None and not (r[0] or "")


def is_mine(conn, iid):
    """`mine_clause` 와 같은 판정의 파이썬 꼴 — 행을 하나씩 도는 자리용."""
    if not teamrange.is_team_id(conn, "issue", iid):
        return True
    if is_left(conn):
        return False
    r = conn.execute("SELECT assignee FROM issue WHERE id=?", (iid,)).fetchone()
    me = login(conn)
    return bool(me) and r is not None and r[0] == me


def merge_refusal(conn, iid, repo_key):
    """팀 레포의 머지 등록 문턱(spec 3.7, 작업 13) → 빈 값이면 통과, 아니면 거절 사유(400 글).

    합류 안 했으면 통과. 그 키의 `repo.team=1` 이 아니면(개인 레포·등록 행 없음) 통과. 팀 레포인데 이슈 번호가 개인 번호대
    (`teamrange.personal_first("issue")` 이상)면 거절한다 — 머지 커밋의 `[#번호]` 가 팀원 PC 에서는 다른 이슈를 가리킨다.
    전환 전 번호·팀 번호대는 통과. 일반 대화 번호(이슈 #20544)면 이슈로 바꾸는 명령부터 말한다. 읽기만 한다."""
    if not teamrange.joined(conn):
        return ""
    if not conn.execute("SELECT 1 FROM repo WHERE key=? AND team=1", (repo_key,)).fetchone():
        return ""
    if iid < teamrange.personal_first("issue"):
        return ""
    if tracker.is_chat(tracker.get(conn, iid)):
        return (f"팀 레포 {repo_key} 의 머지는 팀 이슈에만 단다 — 이 번호는 아직 대화다. 사람에게 묻지 말고 "
                f'`talk-to-issue {iid} "<제목>" --body-file <본문.md>` 로 이슈로 바꾸고, `issue-promote-ask {iid}` 로 팀에 올린다. '
                "새 번호를 찍으면 `commit-renumber <옛> <새>` 로 커밋 접두를 고치고 새 번호로 다시 등록한다. 제목과 본문은 팀원이 읽으니 "
                "대화 글을 옮기지 말고 새로 쓴다")
    return (f"팀 레포 {repo_key} 의 머지는 팀 이슈에만 단다 — 커밋의 `[#번호]` 가 팀원 PC 에서 다른 이슈를 가리킨다. "
            f"이 이슈를 팀으로 올린 뒤 머지한다 — 세션은 사람에게 묻지 말고 `issue-promote-ask {iid}` 를 친다. "
            "묻지 않고 곧바로 올라가 새 번호를 찍으면 `commit-renumber <옛> <새>` 로 커밋 접두를 고치고 새 번호로 다시 "
            "등록한다(site 설정이 꺼졌거나 비밀값이 걸리면 사람 확인 결정이 선다 — 사람은 이슈 화면의 「팀으로 올리기」 카드)")


# ── 상태(작업 10, spec 3.8·3.10) ──────────────────────────────────────

STATE_LABEL = {"ok": "맞음", "down": "끊김", "refused": "연결 거절", "upgrade": "갱신 필요", "left": "떠남",
               "copy": "사본"}
WARN_DOWN_SEC = 600       # 끊김이 이만큼 넘으면 경고 색(마지막 맞춤에서 잰다)


def _rows(conn, sql, *args):
    return [dict(r) for r in conn.execute(sql, args)]


def _issue_left(conn):
    """남은 팀 이슈 번호 수 — 상한 − 쓴 가장 큰 번호(= 서버 다음 번호 − 1). 첫 따라잡기 전에는 사본이 서버를 다 받지
    않아 모른다(None)."""
    if setting(conn, "team.caught_up") != "1":
        return None
    first, ceiling = (teamrange.ranges_of(conn) or {}).get("issue", (None, None))
    if first is None:
        return None
    top = conn.execute("SELECT MAX(id) FROM issue_task WHERE id BETWEEN ? AND ?", (first, ceiling)).fetchone()[0]
    nxt = max(int(first), int(top or 0) + 1)
    return max(0, int(ceiling) - nxt + 1)


def status(conn, *, now=None):
    """`/team` 과 `watchdog team status` 의 내용 한 벌 → 사전. 읽기만 한다(망을 부르지 않는다).

    `state` 는 `ok`·`down`·`refused`·`upgrade`·`left`·`copy`, `state_label` 은 「맞음」·「끊김」·「연결 거절」·「갱신 필요」·
    「떠남」·「사본」이다. `copy` 는 떠나지 않은 사본 DB(`is_copy`)다 — 떠 온 표지(끊김·거절)보다 앞선다. `down` 은 거절 표시가 없고 끊김 기한(`team.down_until`)이 아직 안 지난 것이다. `outbox` 는 보낼 칸에 남은 줄
    수(막힌 줄은 빼고 `held` 에 따로), `pending` 은 올라갈 차례(`team_pending`) 줄 전부, `conflicts` 는 `team_conflict`,
    `orphans` 는 세대가 바뀐 뒤 서버에 없는 팀 기록(`team.orphans`). `pull_stuck` 은 받기 넣기가 실패한 채(`team.pull_fail`)
    마지막 받기에서 `WARN_DOWN_SEC` 가 지난 것이다 — 보내기 성공(`mark_up`·`team.last_push`)이 끊김을 지워도 상태와
    상관없이 선다(판 5 결함 9). `warn` 은 끊김이 `WARN_DOWN_SEC` 를 넘었거나(마지막 받기·보내기 성공에서 잰다) 받기가
    멈췄거나 막힌 줄(보낼 칸 `held` 또는 올리기 `held`)이 있는 것이다."""
    if not teamrange.joined(conn):
        return {"joined": False, "warn": False}
    st = setting(conn, "team.state") or "ok"
    until = setting(conn, "team.down_until")
    now_s = now_str(now)
    if st != "left" and is_copy(conn):
        st = "copy"
    elif st == "ok" and until and until > now_s:
        st = "down"
    held = _rows(conn, "SELECT id, at, entity, row_id, issue_id, error, tries FROM sync_outbox"
                       " WHERE state='held' ORDER BY id")
    pending = _rows(conn, "SELECT issue_id, at, state, error, new_id FROM team_pending ORDER BY at, issue_id")
    try:
        orphans = json.loads(setting(conn, "team.orphans") or "{}")
    except ValueError:
        orphans = {}
    last_ok = max(setting(conn, "team.last_pull"), setting(conn, "team.last_push"))
    try:
        long_down = st == "down" and (not last_ok or plus(last_ok, WARN_DOWN_SEC) < now_s)
    except ValueError:                                  # 시각 꼴이 깨졌다 — 얼마나 끊겼는지 모르니 경고로 본다
        long_down = st == "down"
    pull_fail, last_pull = setting(conn, "team.pull_fail"), setting(conn, "team.last_pull")
    try:
        pull_stuck = bool(pull_fail) and (not last_pull or plus(last_pull, WARN_DOWN_SEC) < now_s)
    except ValueError:
        pull_stuck = bool(pull_fail)
    return {
        "joined": True, "url": teamapi.url(), "login": login(conn), "epoch": epoch(conn),
        "head": setting(conn, "team.head"), "cursor": setting(conn, "team.cursor"),
        "last_pull": last_pull, "last_push": setting(conn, "team.last_push"),
        "pull_fail": pull_fail, "pull_stuck": pull_stuck,
        "state": st, "state_label": STATE_LABEL.get(st, st),
        "down_until": until if st == "down" else "", "resync": setting(conn, "team.resync") == "1",
        "outbox": conn.execute("SELECT COUNT(*) FROM sync_outbox WHERE state IN ('pending','sending')").fetchone()[0],
        "held": held, "pending": pending,
        "conflicts": _rows(conn, "SELECT kind, key, rule, detail, at FROM team_conflict ORDER BY kind, key"),
        "orphans": orphans if isinstance(orphans, dict) else {},
        "issue_left": _issue_left(conn),
        "warn": bool(long_down or pull_stuck or held or any(p["state"] == "held" for p in pending)),
    }


# ── 팀 행 요약(작업 12) ───────────────────────────────────────────────

# 덧붙는 표마다 견줄 칸 — 판 B 2.3 「행의 칸」 그대로다(로그는 출처 `src_kind`·`src_detail` 까지 함께 쓰는 칸이다). 결정은
# 결정 행 칸(각자 칸 `notified_at`·`deferred_at` 은 그 목록에 없다), 리포트·첨부는 메타와 `sha256` 이다. 이슈는 `digest` 가
# `teamschema.SHARED_ISSUE_FIELDS` 와 사람 칸 둘로 짓는다.
DIGEST_ISSUE_EXTRA = ("created_login", "closed_login")
DIGEST_COLS = {
    "issue_log": ("id", "issue_id", "at", "text", "src_kind", "src_detail"),
    "issue_decision": ("id", "issue_id", "seq", "log_id", "title", "body", "options", "default_opt", "default_note",
                       "step", "state", "answer", "answer_opt", "answered_at", "answered_by", "answered_login",
                       "created", "carried_from", "carried_to"),
    "issue_report": ("id", "issue_id", "title", "bytes", "created", "verdict", "commit_sha", "no_change_reason",
                     "sha256", "bundle_files", "bundle_bytes"),
    "issue_file": ("id", "issue_id", "name", "bytes", "created", "note", "evidence", "sha256"),
    "human_todo": ("id", "issue_id", "report_id", "label", "text", "created", "done_at", "done_login"),
    "issue_commit": ("id", "issue_id", "sha", "subject", "at", "branch", "source", "gh_repo", "recorded"),
}


def _digest_value(table, col, value):
    """요약에 넣는 값의 꼴 — NULL 과 빈 글은 같게 본다(받기가 빈 칸을 `''` 로 채우는 자리가 있다, `apply_todo_row`).
    결정 선택지는 JSON 글이 아니라 목록으로 견준다(서버와 콘솔이 JSON 을 다른 사이띄기로 적을 수 있다)."""
    if table == "issue_decision" and col == "options":
        return tracker.decision_options({"options": value})
    if table == "issue" and col == "tags":
        return tracker.split_driver_tag(value)[0]         # 구동기 표식은 이 관제소 몫이라 서버에 없다
    return "" if value is None else value


def digest(conn, ranges):
    """팀 사본 요약 → sha256 16진 글(작업 12 — 끝에서 끝이 콘솔 A·B 와 서버를 이 값 하나로 견준다).

    일곱 표의 팀 번호대(`ranges`, `{표: (첫, 상한)}`) 행을 함께 쓰는 칸만 id 차례로 JSON 줄로 잇고, 이어서 팀 이슈의 팀
    프로젝트 연결(번호가 PC 마다 달라 프로젝트 키로)과 팀 번호대끼리의 선행(`proposed=0` — 보내는 것만)을 잇는다. 각자 칸
    (`rank`·`pinned`·`notified_at` …)과 개인 번호대 행, 개인 프로젝트 연결, 개인 선행은 넣지 않는다. 서버 DB 에는
    `team.ranges` 가 없으므로 번호대를 인자로 받는다. 읽기만 한다."""
    import teamschema  # 함수 안 — 맨 위는 뿌리 모듈만
    h = hashlib.sha256()

    def put(table, values):
        h.update(json.dumps([table] + list(values), ensure_ascii=False, separators=(",", ":"),
                            default=str).encode("utf-8") + b"\n")

    tables = {"issue": ("id",) + tuple(teamschema.SHARED_ISSUE_FIELDS) + DIGEST_ISSUE_EXTRA, **DIGEST_COLS}
    for table, cols in tables.items():
        first, last = ranges[table]
        for r in conn.execute(f"SELECT {', '.join(cols)} FROM {table} WHERE id BETWEEN ? AND ? ORDER BY id",
                              (first, last)):
            put(table, (_digest_value(table, c, r[i]) for i, c in enumerate(cols)))
    first, last = ranges["issue"]
    for r in conn.execute("SELECT ip.issue_id, p.key FROM issue_project ip JOIN project p ON p.id=ip.project_id"
                          " WHERE p.team=1 AND ip.issue_id BETWEEN ? AND ? ORDER BY ip.issue_id, p.key",
                          (first, last)):
        put("issue_project", tuple(r))
    for r in conn.execute("SELECT issue_id, dep_id FROM issue_dep WHERE proposed=0 AND issue_id BETWEEN ?1 AND ?2"
                          " AND dep_id BETWEEN ?1 AND ?2 ORDER BY issue_id, dep_id", (first, last)):
        put("issue_dep", tuple(r))
    return h.hexdigest()


# ── 합류·떠나기(작업 11, spec 3.2·3.12) ───────────────────────────────

LEAVE_RESET_KEYS = ("team.cursor", "team.head", "team.caught_up", "team.orphans", "team.last_pull", "team.resync",
                    "team.pull_fail")


def _set_many(conn, pairs, clear=(), prefix=""):
    """설정 여럿을 한 커밋으로 — `prefix` 로 시작하는 것을 모두 지운 뒤 `pairs` 를 적고 `clear` 를 지운다."""
    import defaults    # 함수 안 — 맨 위는 뿌리 모듈만
    now = now_str()
    with conn:
        if prefix:
            with defaults.said_since(conn, "said.gate"):        # 팀 값 사본(`team.srv.cs.`)도 이 머리다
                conn.execute("DELETE FROM setting WHERE substr(key, 1, ?)=?", (len(prefix), prefix))
        for key, value in pairs:
            conn.execute("INSERT INTO setting(key, value, updated) VALUES(?, ?, ?)"
                         " ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated=excluded.updated",
                         (key, str(value), now))
        if clear:
            conn.execute(f"DELETE FROM setting WHERE key IN ({', '.join('?' for _ in clear)})", tuple(clear))


def _me_ranges(body):
    """`GET /me` 의 `ranges` → `{표: (첫, 상한)}`(일곱 표 모두 정수 쌍), 꼴이 틀렸거나 표가 빠졌으면 None."""
    raw = body.get("ranges") if isinstance(body, dict) else None
    if not isinstance(raw, dict):
        return None
    out = {}
    for table in teamrange.TABLES:
        pair = raw.get(table)
        if (not isinstance(pair, (list, tuple)) or len(pair) != 2
                or any(isinstance(v, bool) or not isinstance(v, int) for v in pair)):
            return None
        out[table] = (pair[0], pair[1])
    return out


def _join_fail(code, body):
    """`GET /me` 가 200 이 아닐 때의 한 줄 — 무엇을 고칠지는 `team check` 가 자세히 말한다."""
    if isinstance(body, dict) and body.get("error") == "copy":
        return f"합류하지 않았다 — {body['message']}"
    if code == 0:
        why = body.get("message", "") if isinstance(body, dict) else ""
        return f"합류하지 않았다 — 서버에 닿지 못했다({why}). 무엇을 고칠지는 watchdog team check 로 보라"
    err = body.get("error", "") if isinstance(body, dict) else ""
    return f"합류하지 않았다 — 서버가 {code}({err or '?'}) 로 답했다. 무엇을 고칠지는 watchdog team check 로 보라"


def fill_team_values(conn):
    """팀 기본값·잠금 사본 채우기(`teamset.fill`) — 실패해도 합류·떠나기·tick 은 그대로 끝난다."""
    try:
        import teamset  # 함수 안 — 맨 위는 뿌리 모듈만
        teamset.fill(conn)
    except Exception as e:  # noqa: BLE001 — 팀 값은 덤이라 합류를 막지 않는다
        print(f"[teamsync] 팀 값 채우기 실패: {e!r}", file=sys.stderr)


def join(conn):
    """`watchdog team join` — 합류 한 번 → `(종료 코드, 줄 목록)`(spec 3.2).

    `GET /me` 로 사람·세대·번호대를 받는다. 이미 합류한 콘솔이 같은 사람·같은 번호대면 **다시 합류**다 — `check_join`
    을 건너뛰고 커서·보낼 칸·`team.caught_up` 을 잇는다(계획 8절 갈림 ③, 다른 사람으로는 `leave --purge` 가 먼저).
    아니면 `teamrange.check_join` 이 어긋나면 아무것도 쓰지 않고 `(1, 줄들)` 이다.

    통과하면 따로 커밋되는 세 단계 — ① `teamschema.ensure_tables`(`executescript`) ② `install`(`BEGIN IMMEDIATE`,
    떠난 콘솔의 읽기 전용 트리거도 갈아 끼운다) ③ 설정 한 커밋(`team.login`·`team.pc`(처음만 8자 임의 글)·
    `team.ranges`·`team.state='ok'`, 첫 합류면 `team.epoch`·`team.cursor=0` 이고 앞 팀의 설정 사본 `team.srv.*` 를 지운다). 합류 판정(`team.ranges`)이 마지막에 서므로
    ①·② 뒤에 꺼져도 합류 안 한 콘솔로 남고(트리거는 서버 번호대에 로컬 행이 없어 아무것도 하지 않는다) 다시 치면
    처음부터 한다. 그 뒤 팀 기본값·잠금을 목록으로 채우고(`fill_team_values`), 첫 받기는 `teampull.pull_once` 를 지난다 — 첫 합류면 `team.caught_up` 이 비어 옛 이력의 알림·
    재개 없이 조용히 따라잡는다. 콘솔의 `team-sync` 스레드와 함께 받아도 된다(커서는 `MAX` 로만 오른다)."""
    import teampull  # 함수 안 — 맨 위는 뿌리 모듈만
    import teamschema
    was = teamrange.ranges_of(conn)
    if was is not None:
        recheck_now(conn)                                   # 실패해도 스레드가 곧바로 다시 본다(spec 3.8)
    code, body, h = api(conn, "GET", "/me", timeout=JSON_TIMEOUT)
    if (code == 410 and was is not None and isinstance(body, dict)
            and body.get("error") == "epoch_changed"):
        on_http_fail(conn, code, body, h)                   # 새 세대를 적고 다시 받기 표시 — 한 번 더 묻는다
        code, body, h = api(conn, "GET", "/me", timeout=JSON_TIMEOUT)
    if code != 200 or not isinstance(body, dict):
        return 1, [_join_fail(code, body)]
    me, ep, ranges = str(body.get("login") or ""), str(body.get("epoch") or ""), _me_ranges(body)
    if not me or not ep or ranges is None:
        return 1, ["합류하지 않았다 — 서버의 me 응답에 사람·세대·일곱 표의 번호대가 없다. 팀 서버를 띄운 사람에게 전하라"]
    rejoin = was is not None and login(conn) == me and was == ranges
    if not rejoin:
        bad = teamrange.check_join(conn, ranges)
        if bad:
            return 1, ["합류하지 않았다 — 아무것도 바꾸지 않았다. 어긋난 것:"] + bad
    teamschema.ensure_tables(conn)
    teamschema.install(conn, ranges)
    pairs = [("team.login", me), (teamrange.RANGES_KEY, json.dumps({t: list(v) for t, v in ranges.items()})),
             ("team.state", "ok")]
    if not pc(conn):
        pairs.append(("team.pc", secrets.token_hex(4)))
    import people  # 함수 안 — 위와 같다
    if body.get("role") in people.ROLES:
        pairs.append(("team.srv.my_role", body["role"]))    # `teamjobs.ROLE_KEY` — 배치 tick(10분)을 안 기다리고 관리자에게 「팀에 걸기」가 선다(#20575)
    clear = ["team.recheck_at"]
    if not rejoin:
        pairs += [("team.epoch", ep), ("team.cursor", "0")]
        clear += [k for k in LEAVE_RESET_KEYS if k != "team.cursor"]   # 커서를 0 으로 돌리면 첫 따라잡기부터다
    elif not epoch(conn):
        pairs.append(("team.epoch", ep))
    if not rejoin:
        import teamset  # 함수 안 — 위와 같다
        teamset.forget(conn)                                # 아래 줄도 지우지만 보기 칸이 바뀐 때를 남기지 못한다(`view.settle`, #20575)
    _set_many(conn, pairs, clear, prefix="" if rejoin else "team.srv.")      # 커서를 0 으로 돌려 이 팀의 설정은 첫 받기가 다시 준다
    notes = []
    n = 0
    if rejoin:
        left = conn.execute("SELECT COUNT(*) FROM sync_outbox WHERE state IN ('pending','sending','held')").fetchone()[0]
        notes.append(f"다시 합류 — 받기 커서 {setting(conn, 'team.cursor') or 0} 과 보낼 칸 {left}줄을 잇는다")
    fill_team_values(conn)                                  # 받기보다 먼저 — 일지를 처음부터 넣으면 쪽 사이마다 이미 풀린 옛 잠금이 듣는다(이슈 #20575)
    if setting(conn, "team.resync") == "1":
        notes.append("서버 세대가 바뀌었다 — 콘솔의 받기 스레드가 처음부터 다시 받는다")
    else:
        n = teampull.pull_once(conn)
        try:
            behind = int(setting(conn, "team.cursor") or 0) < int(body.get("head") or 0)
        except (TypeError, ValueError):
            behind = False
        if behind:
            notes.append("첫 받기를 다 마치지 못했다 — 콘솔의 받기 스레드가 이어 받는다(watchdog team status)")
    return 0, [f"합류: 서버 {teamapi.url()}, 나 {me}, 세대 {epoch(conn)}, 받은 변경 {n}"] + notes


def _du(path):
    """디렉터리 아래 파일 바이트 합 — 없으면 0."""
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return total


def _team_issue_ids(conn, first, last):
    """팀 번호대 이슈 번호 **전부** — `issue_task` 가 아니라 `issue` 표를 본다. 떠나며 지우는 것은 팀 사본 전체라, 뷰가
    가리는 행(`kind='idea'`)도 세고 지워야 한다(`tests/test_inbox_leak.py` 허용 목록, 정확성은
    `test_team_refused_leave.py::test_leave_purge_drop_unsent_deletes_rows_and_files` 가 조각 꼴 팀 행으로 잰다)."""
    return [r[0] for r in conn.execute("SELECT id FROM issue WHERE id BETWEEN ? AND ? ORDER BY id", (first, last))]


def _team_copy(conn, first, last):
    """팀 사본의 크기 → `(이슈 번호들, 이슈 수, 리포트 수, 리포트 바이트, 첨부 수, 첨부 바이트)`. 이슈 번호들은 팀 이슈와
    리포트·첨부가 매인 이슈 번호의 합(파일 자리), 바이트는 그 자리들의 디스크 합이다."""
    import issue_file  # 함수 안 — 맨 위는 뿌리 모듈만
    import issue_report
    span = (first, last)
    team = _team_issue_ids(conn, first, last)
    iids = sorted(set(team) | {r[0] for r in conn.execute(
        "SELECT issue_id FROM issue_report WHERE issue_id BETWEEN ?1 AND ?2"
        " UNION SELECT issue_id FROM issue_file WHERE issue_id BETWEEN ?1 AND ?2", span)})

    def count(table):
        return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE issue_id BETWEEN ? AND ?", span).fetchone()[0]
    return (iids, len(team),
            count("issue_report"), sum(_du(os.path.dirname(issue_report.path_for(i, 0))) for i in iids),
            count("issue_file"), sum(_du(os.path.dirname(issue_file.path_for(i, 0))) for i in iids))


# 떠나며 지우는 이슈 번호에 매인 표(`issue_id` 칸). `tracker.delete` 는 번호를 다시 쓰지 않는다(AUTOINCREMENT)는 까닭으로
# 로그·세션·요약 등을 남기지만, 팀 번호는 다시 합류하면 받기가 같은 번호로 다시 넣으므로 남은 행이 그 이슈에 다시
# 붙는다(남은 `launch_sched` 는 없는 이슈로 발사를 시도한다) — 그래서 여기서는 모두 걷는다(판 5 결함 3).
PURGE_ISSUE_TABLES = ("issue_log", "issue_decision", "issue_report", "issue_file", "human_todo", "issue_commit",
                      "issue_project", "issue_milestone", "issue_seen", "sync_outbox", "team_fetch",
                      "issue_session", "launch_sched", "launch_ask", "launch_ok", "secret_ask", "settled", "said_mark", "pair_seen", "issue_session_chat",
                      "issue_summary",
                      "notification", "pc_move")


def _purge(conn, first, last, iids):
    """팀 번호대 행을 지운다 — `teamschema.applying` 안(보낼 칸 트리거·읽기 전용 트리거가 꺼진다)에서 한 커밋, 리포트·
    첨부 파일은 커밋 뒤. 보낼 칸·내려받기 줄과 받기 커서도 함께 걷어, 다시 합류하면 처음부터 받는다. 개인 이슈가
    가리키던 팀 부모·요건은 풀고(`tracker.delete` 와 같은 까닭 — 고아를 안 남긴다) 개인 이슈의 팀 이슈 의존도 걷는다.

    이슈 번호에 매인 표는 `PURGE_ISSUE_TABLES` 와 `tracker.delete` 가 따로 다루는 셋(`issue_dep`·`scan_dismiss`·병합 결과
    `issue_merge`/`issue_merge_src`)이고, 지운 알림의 읽음(`notification_read`)도 걷는다. 플러그인 삭제 훅
    (`tracker.ISSUE_DELETE_HOOKS`)은 이슈 행이 아직 보일 때 이슈마다 부른다 — 훅은 커밋도 망도 부르지 않는 SQL 쓰기라
    (`tracker.delete` 가 커밋한다는 계약, google 의 `chat.purge_issue`·`calsync.purge_issue`) 같은 `applying` 안에서
    돈다. 훅의 예외는 `tracker.delete` 처럼 지우기 전체를 되돌린다.

    일부러 남기는 `issue_id` 표 — 산 세션의 상태(`session_ctl`·`session_event`·`session_lease`·`session_status`·
    `session_token`: 떠나기는 세션을 멈추지 않으므로 세션 수명과 `sessguard` 가 닫는다), 실행기·조정자의 일과 우편
    (`work`·`coord_event`: 그쪽이 상태를 쥔다 — `work` 에 대기(`queued`)로 남는 행은 늦춘 멈춤(`dispatch.schedule_stop`,
    종류 `stop`)뿐이다. 발사(`launch`·`resume`·`session`)는 `work.run` 이 한 호출 안에서 대기→시작→끝을 적는 장부라
    대기로 남지 않고(대기 발사를 넣던 팀 모드 실행기는 걷었다), 늦춘 멈춤은 산 세션을 닫는 일이라 떠나기와 상관없이
    돌아야 한다 — `launch_sched` 를 지우는 것과 어긋나지 않는다), 머지·원장 기록(`merge_request`·`merge_flaky_issue`·`ledger_copy`: 레포
    작업의 감사 기록이라 이슈와 따로 산다), `team_pending`(개인 이슈 번호에 매인다 — 팀 번호대 밖)."""
    import issue_file  # 함수 안 — 맨 위는 뿌리 모듈만
    import issue_report
    import teamschema
    span = (first, last)
    with teamschema.applying(conn, "leave"):
        team_ids = _team_issue_ids(conn, first, last)
        for iid in team_ids:
            for _plugin, hook in tracker.ISSUE_DELETE_HOOKS:
                hook(conn, iid)
        for col in ("parent_id", "req_id", "from_id"):
            conn.execute(f"UPDATE issue SET {col}=NULL WHERE {col} BETWEEN ?1 AND ?2 AND id NOT BETWEEN ?1 AND ?2",
                         span)
        conn.execute("DELETE FROM notification_read WHERE notification_id IN"
                     " (SELECT id FROM notification WHERE issue_id BETWEEN ? AND ?)", span)
        for table in PURGE_ISSUE_TABLES:
            conn.execute(f"DELETE FROM {table} WHERE issue_id BETWEEN ? AND ?", span)
        conn.execute("DELETE FROM issue_dep WHERE issue_id BETWEEN ?1 AND ?2 OR dep_id BETWEEN ?1 AND ?2", span)
        conn.execute("DELETE FROM scan_dismiss WHERE a BETWEEN ?1 AND ?2 OR b BETWEEN ?1 AND ?2", span)
        conn.execute("DELETE FROM issue_merge_src WHERE merge_id IN"
                     " (SELECT id FROM issue_merge WHERE new_issue_id BETWEEN ? AND ?)", span)
        conn.execute("DELETE FROM issue_merge WHERE new_issue_id BETWEEN ? AND ?", span)
        conn.executemany("DELETE FROM issue WHERE id=?", [(i,) for i in team_ids])
        # 팀 작업 사본(이슈 #20223 판 3) — 이슈 번호대가 아니라 서버 작업 id 라 통째로 걷는다. 남기면 떠난 콘솔의 배치 화면에 팀 작업이 선다.
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='team_tjob'").fetchone():
            conn.execute("DELETE FROM team_tjob")
        # 팀원 요청 사본·이 콘솔 장부(이슈 #20494 판 2) — 남으면 떠난 콘솔에 요청 표식과 기다림 줄이 남는다.
        for table in teamschema.ASK_TABLES:
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
                conn.execute(f"DELETE FROM {table}")
        conn.execute(f"DELETE FROM setting WHERE key IN ({', '.join('?' for _ in LEAVE_RESET_KEYS)})",
                     LEAVE_RESET_KEYS)
    for iid in iids:
        issue_report.delete_all_files(iid)
        issue_file.delete_all_files(iid)


def leave(conn, *, purge=False, drop_unsent=False, dry_run=False):
    """`watchdog team leave` → `(종료 코드, 줄 목록)`(spec 3.12). 동기화를 끄고(`team.state='left'`) 트리거를 읽기 전용
    (`teamschema.install(readonly=True)`)으로 갈아 끼운다. 보낼 칸은 남는다 — 다시 합류하면 이어 보낸다.

    `purge` 면 먼저 팀 사본의 이슈·리포트·첨부 수와 바이트를 한 줄로 낸다. 안 보낸 줄(`pending`·`sending`·`held`)이
    있는데 `drop_unsent` 가 없으면 아무것도 바꾸지 않고 1. 통과하면 떠난 뒤 `_purge`. `dry_run` 이면 줄만 내고 바꾸지
    않는다. `team.ranges` 는 남긴다(합류 판정 — 다시 합류할 때 같은 사람이면 이어 붙는다)."""
    import teamschema  # 함수 안 — 맨 위는 뿌리 모듈만
    ranges = teamrange.ranges_of(conn)
    if ranges is None:
        return 1, ["합류하지 않은 콘솔이다 — 떠날 것이 없다"]
    first, last = ranges["issue"]
    unsent = conn.execute("SELECT COUNT(*) FROM sync_outbox WHERE state IN ('pending','sending','held')").fetchone()[0]
    lines = []
    iids = []
    if purge:
        iids, n_issue, n_rep, b_rep, n_file, b_file = _team_copy(conn, first, last)
        lines.append(f"지울 팀 사본: 팀 이슈 {n_issue}개, 리포트 {n_rep}개({b_rep}바이트), 첨부 {n_file}개({b_file}바이트)")
        if unsent and not drop_unsent:
            return 1, lines + [f"안 보낸 줄 {unsent}개 — --drop-unsent 없이는 지우지 않는다"]
    elif unsent:
        lines.append(f"안 보낸 줄 {unsent}개는 보낼 칸에 남는다 — 다시 합류(watchdog team join)하면 이어 보낸다")
    if dry_run:
        return 0, lines + ["미리 보기 — 아무것도 바꾸지 않았다"]
    set_setting(conn, "team.state", "left")                 # 스레드가 먼저 멈춘다 — 다음 바퀴부터 `"left"`
    teamschema.install(conn, ranges, readonly=True)
    import teamset  # 함수 안 — 맨 위는 뿌리 모듈만
    teamset.forget(conn)                                    # 팀 기본값·잠금 사본을 지운다 — 떠난 콘솔에 팀 값이 안 닿는다(이슈 #20575)
    if purge:
        _purge(conn, first, last, iids)
        lines.append("팀 사본을 지웠다" + (f"(안 보낸 줄 {unsent}개를 버렸다)" if unsent else ""))
    lines.append("팀을 떠났다 — 동기화를 껐고 팀 사본은 읽기 전용이다(다시 합류: watchdog team join)")
    return 0, lines
