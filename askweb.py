"""팀원 요청(이슈 #20494 판 2 Task 6) — 관제소 화면이 팀 서버의 요청 끝점을 부르는 얇은 층.

부르는 것은 사람이 화면에서 누른 폼뿐이다(요청 카드 `askcard`, 판 2 Task 7 의 `/asks`). 명령 출처 머리나 세션 머리가 실린 요청은 부르는
쪽이 `from_session` 으로 먼저 403 으로 거절한다 — 에이전트는 초안까지다(설계서 4절 1).

- **못 닿으면 쌓지 않는다.** 서버에 못 닿은 쓰기는 `Unreachable` 로 끝나고 보낼 칸(`sync_outbox`)에도 아무것도 안 남는다. 나갔는지 모르는
  답을 두지 않는다(설계서 9절). 같은 `op_id` 로 다시 누르면 서버가 한 번만 받는다.
- **비밀값은 두 번 훑는다.** 서버가 패턴으로 훑고(`server/asksecret`), 화면에서 보낼 때는 이 PC 의 실제 값까지 아는 `local_hits` 가 먼저
  훑는다(설계서 5.3). 규칙을 못 읽으면 `RuntimeError` 로 보내기를 막는다 — 못 닿음(`Unreachable`)과 가른다."""
import json

import teamsync

READ_TIMEOUT = 3          # 카드 조각이 서버 요청을 읽는 기다림 상한(초) — 못 닿으면 사본으로 그린다(계획 결정 8)


class Unreachable(Exception):
    """팀 서버에 닿지 못했다(또는 읽기가 서버 답이 아니었다) — 쓰기는 하나도 안 나갔다. `code` 는 서버가 답한 코드(못 닿음이면 0)."""

    def __init__(self, message, code=0):
        super().__init__(message)
        self.code = int(code or 0)


def from_session(src):
    """`console.Handler._req_src()` 의 (갈래, 라벨, 세션) → 명령이나 세션이 보낸 요청인가. 갈래가 `cli` 이거나 세션 칸이 차면 참."""
    kind, _detail, sid = (tuple(src) + ("", "", ""))[:3]
    return kind == "cli" or bool(sid)


def _rules():
    """이 PC 의 비밀값 규칙 — 못 읽으면 `RuntimeError`(보내기를 막는다)."""
    import teampromote      # 늦은 import — 합류한 콘솔에서만 쓰는 무거운 모듈이다
    try:
        return teampromote._secret_rules()
    except Exception as e:  # noqa: BLE001 — 규칙 파일 없음(pubgate.ScrubMissing)·깨진 값 모두 「규칙을 못 읽었다」다
        raise RuntimeError(f"비밀값 규칙을 읽지 못했다: {e}") from e


def local_hits(parts):
    """(자리, 글) 목록 → 걸린 곳 `[{"where", "line", "rule"}]`(1부터 센 줄, 값은 싣지 않는다). 규칙은 `teampromote._secret_rules()` —
    scrub 패턴과 이 PC 의 실제 비밀값. 규칙을 못 읽으면 `RuntimeError`."""
    rules = _rules()
    out, seen = [], set()
    for where, text in parts:
        for n, line in enumerate(str(text or "").splitlines(), 1):
            for name, pat in rules:
                key = (where, n, name)
                if key not in seen and pat.search(line):
                    seen.add(key)
                    out.append({"where": where, "line": n, "rule": name})
    return out


def _dumps(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _src(iid):
    return teamsync.wire_src("web", f"POST /issues/{int(iid)}/ask-turn")


def read(conn, iid):
    """`GET /asks/<번호>`(제한 `READ_TIMEOUT` 초) → 서버 답 `{"ask": …, "answer_draft": …}`. 못 닿았거나 서버가 200 이 아니면 `Unreachable`."""
    code, body, _h = teamsync.api(conn, "GET", f"/asks/{int(iid)}", timeout=READ_TIMEOUT)
    if code == 200 and isinstance(body, dict) and isinstance(body.get("ask"), dict):
        return body
    msg = body.get("message", "") if isinstance(body, dict) else ""
    raise Unreachable(msg or f"서버 답 {code}", code)


def _write(conn, path, body):
    code, resp, _h = teamsync.api(conn, "POST", path, json_bytes=_dumps(body), timeout=teamsync.JSON_TIMEOUT)
    if not code:
        raise Unreachable(resp.get("message", "") if isinstance(resp, dict) else "", 0)
    if 200 <= code < 300:
        teamsync.wake()                  # 사본을 곧 맞춘다(동기화 스레드가 서버 일지를 받는다)
    return code, resp if isinstance(resp, dict) else {}


def turn(conn, iid, action, given, *, op_id):
    """`POST /asks/<번호>/turn` → (코드, 답). `given` 은 그 동작의 칸(`answers`·`rev`·`text`·`items`)과 `allow`(서버가 돌려준 것만).
    출처는 `wire_src("web", "POST /issues/<번호>/ask-turn")` 다. 코드 0(못 닿음)이면 `Unreachable`, 4xx·5xx 는 그대로 돌려준다."""
    body = {"op_id": op_id, "action": action, **given, "src": _src(iid)}
    return _write(conn, f"/asks/{int(iid)}/turn", body)


def save_answer_draft(conn, iid, answers, *, op_id, rev=None):
    """`POST /asks/<번호>/draft`(답 초안 세션의 답, 판 3) → (코드, 답). `answers` 는 `askdraft.parse_output` 이 고른 사실 물음의 답
    (`{"seq","answer","opt","unsure","basis"}`)이고 서버가 `by="agent"` 로 적는다. `rev` 가 없으면 첫 저장이다 — 이미 답 초안이 있으면 409.
    `rev` 를 주면 그 판의 초안을 덮고, 그사이 바뀌었으면 409 다. 사람이 먼저 답했으면(요청이 `waiting` 이 아니면) 어느 쪽이든 409 다.
    못 닿으면 `Unreachable`, 4xx·5xx 는 그대로 돌려준다."""
    body = {"op_id": op_id, "answers": list(answers), **({"rev": int(rev)} if rev is not None else {})}
    return _write(conn, f"/asks/{int(iid)}/draft", body)


def close(conn, iid, *, op_id):
    """`POST /asks/<번호>/close`(물은 사람이 끝낸다) → (코드, 답). 못 닿으면 `Unreachable`."""
    return _write(conn, f"/asks/{int(iid)}/close", {"op_id": op_id, "src": _src(iid)})


# ── `/asks` 화면(판 2 Task 7) — 목록·초안 읽기와 보내기 ─────────────────────────

def _read(conn, path, query=None):
    """GET 하나(제한 `READ_TIMEOUT` 초) → (코드, 답). 못 닿았으면(코드 0) `Unreachable`, 서버 답은 코드째 돌려준다."""
    code, body, _h = teamsync.api(conn, "GET", path, query=query, timeout=READ_TIMEOUT)
    if not code:
        raise Unreachable(body.get("message", "") if isinstance(body, dict) else "", 0)
    return code, body if isinstance(body, dict) else {}


def box(conn, which):
    """`GET /asks?box=in|out` → 답(`asks`·`me`·`people`·`repos`). 200 이 아니면 `Unreachable`(그 코드)."""
    code, body = _read(conn, "/asks", {"box": which})
    if code != 200 or not isinstance(body.get("asks"), list):
        raise Unreachable(body.get("message", "") or f"서버 답 {code}", code)
    return body


def drafts(conn):
    """`GET /asks/drafts` → 내 초안 목록(요청·답 초안 둘 다). 200 이 아니면 `Unreachable`."""
    code, body = _read(conn, "/asks/drafts")
    if code != 200 or not isinstance(body.get("drafts"), list):
        raise Unreachable(body.get("message", "") or f"서버 답 {code}", code)
    return body["drafts"]


def draft(conn, draft_id):
    """`GET /asks/drafts/<초안>` → (코드, 답). 남의 것·없는 것(이미 보냈거나 버림)은 404 를 그대로 돌려준다. 못 닿으면 `Unreachable`."""
    return _read(conn, f"/asks/drafts/{int(draft_id)}")


def save_fields(conn, draft_id, fields, *, rev, op_id):
    """`POST /asks/drafts`(초안 고치기) → (코드, 답). `fields` 는 관제소 폼이 고치는 칸(`to`·`visible`·`viewers`·`due_at`)만이고,
    `rev` 는 화면이 읽은 것 — 그사이 바뀌었으면 서버가 409 `rev_changed` 와 지금 초안(`draft`)을 낸다. 못 닿으면 `Unreachable`.
    서버는 이 쓰기를 `by="agent"` 로 적는다(초안 끝점은 늘 그렇다, 계획 결정 10)."""
    return _write(conn, "/asks/drafts", {"op_id": op_id, "draft_id": int(draft_id), "rev": rev, **fields})


def send(conn, draft_id, *, rev, allow, op_id):
    """`POST /asks/drafts/<초안>/send` → (코드, 답). 출처는 `wire_src("web", "POST /asks/draft/<초안>/send")`, `allow` 는 서버가 422
    `secret_found` 로 돌려준 값만(없으면 싣지 않는다, P9). 같은 `op_id` 에 같은 바이트면 서버가 처음 응답을 재생한다. 못 닿으면 `Unreachable`."""
    body = {"op_id": op_id, "rev": rev, **({"allow": allow} if allow else {}),
            "src": teamsync.wire_src("web", f"POST /asks/draft/{int(draft_id)}/send")}
    return _write(conn, f"/asks/drafts/{int(draft_id)}/send", body)
