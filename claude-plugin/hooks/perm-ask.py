#!/usr/bin/env python3
"""권한 요청 폰 답 훅(이슈 #1992·#20020) — `PermissionRequest` 에 걸린다(`hooks.json`, timeout 259260초).

백그라운드 세션(그 안의 subagent 포함)이 사람 승인을 기다리면, 관제소에 요청을 만들고(`POST /api/perm`) 관제소가 사람에게
폰 알림을 낸다. 사람이 알림이 여는 화면에서 승인·거절하면 이 훅이 그 답을 읽어(`GET /api/perm/<id>`, 3초마다 — 관제소는 이 물음을
요청의 맥박으로 읽는다) 세션에 낸다 — 터미널 접속 없이 세션이 이어 간다. 권한 요청의 만들기 본문에는 `watch: 1` 을 싣는다 — 먼저
끝난 요청을 스스로 닫는 훅이라는 표지이고, 관제소는 그 표지가 있을 때만 마감을 3일로 준다. 마감(서버가 준 `ttl_sec`)에 닿으면 요청을
닫고(`POST /api/perm/<id>/expire`) 아무것도 내지 않는다 — 터미널 창만 남는다. 만들기 응답의 `wait` 가 거짓이면(폰에 알림이 안
갔고 이슈 패널이 답할 수도 없는 질문 카드) 기다리지 않고 바로 끝난다. `wait` 가 없는 옛 콘솔이면 `notified` 를 본다.

먼저 끝난 요청(이슈 #20020): 사람이 터미널에서 먼저 답하거나 Claude Code 가 스스로 거절해도 이 훅은 살아 있을 수 있다. 그래서 물을
때마다 셋을 보고, 하나라도 참이면 까닭을 실어 `POST /api/perm/<id>/terminal` 로 닫고 아무것도 내지 않는다(질문 카드에는 안 건다).
- 세션 기록에 같은 도구 호출의 결과가 있다(`CallWatch`, 기록 자리는 `call_log`) — `answered`·`denied`.
- 부모 프로세스가 바뀌었다 — Claude 가 신호를 줄 틈 없이 죽었다(SIGKILL·OOM). `gone`. 안 보면 고아가 된 훅이 맥박을 3일 동안 잇는다.
- 본 세션의 요청인데 세션 등록부의 상태가 `waiting` 을 벗어났다(`DialogWatch`) — `answered`. 터미널에서 승인한 명령이 몇 분 돌면
  그동안 기록에는 결과가 없다. subagent 의 요청은 훅이 기다리는 내내 `busy` 라 이것을 안 본다.
서버의 답(승인·거절)을 내기 직전에도 한 번 더 본다 — 이미 끝났으면 답을 내지 않고 같은 길로 알려, 화면이 답이 먹었다고 말하지 않게
한다. 등록부가 막 `waiting` 을 벗어나 아직 확실하지 않으면 몇 초 더 보고 정한다. 승인이면 작업 허가(`lib/permit.py`)도 보고, 관제소와
끊긴 작업자 PC 면 이어질 때까지 기다렸다 낸다. 거절은 안 기다린다.

멈춤 신호(이슈 #20020): 터미널에서 Esc 로 거절하면 하네스가 이 훅에 SIGTERM 을 보낸다(2.1.337 실측). 권한 요청 행이 있으면 한 번 더
기록을 보고 `/terminal` 을 짧게 친 뒤(까닭 `answered`·`denied`, 아직 결과가 없으면 `gone`) 출력 없이 0 으로 끝난다(`StopGuard`,
SIGHUP·SIGINT 도 같다). 그래서 늦게 누른 승인을 관제소가 받지 않는다. 이 훅이 SIGKILL 로 죽으면 맥박이 끊겨 1분 뒤 닫힌다.
`hooks.json` 이 이 훅을 `exec` 로 부르는 것도 이 때문이다 — 안 그러면 신호가 앞의 셸에서 멈추고, 부모도 Claude 가 아니라 그 셸이다.
질문 카드에는 걸지 않는다.

질문 카드(`AskUserQuestion`, 이슈 #2112 설계 5.6): 만들기 본문에 `can_answer: true` 를 싣고 1초마다 묻는다.
- 패널 답: 서버 상태가 `allow` 이고 `answers` 가 비지 않은 dict 면 `updatedInput` 에 도구 입력 + `answers` 를 실어
  allow 를 낸다 — 세션은 그 답으로 이어 간다.
- 터미널 답: 훅이 시작할 때 기록(`transcript_path`)의 크기를 재 두고, 그 뒤에 붙은 줄에서 같은 질문의 답 행
  (`card_answered`)을 보면 `POST /api/perm/<id>/terminal`(빈 본문)로 닫고 아무것도 내지 않는다.
- 마감: `wait` 로 기다린 카드(이슈 카드)는 마감을 친 뒤 그 답이 `allow`+answers 가 아니면 `CARD_DEADLINE_MSG` 를 실은
  deny 를 낸다 — 세션은 턴을 끝내고 다음 글(패널 답)을 기다린다. `interrupt` 는 싣지 않는다(실으면 세션이 관제소 답을
  「사용자 답이 아니다」며 거부한다). 이슈에 안 붙은 카드·그 밖 도구는 지금처럼 출력 없음.

지키는 것:
- **이 훅은 스스로 allow 를 만들지 않는다.** allow 는 서버가 돌려준 상태가 정확히 `allow` 일 때만 낸다.
- **어떤 실패든 출력 없이 0 으로 끝난다** — 포그라운드 세션(env `CLAUDE_JOB_DIR` 없음), 관제소를 못 찾음, 토큰·주소
  없음, 요청 실패(접속·4xx·5xx·10초), 예외. 그러면 하네스가 지금처럼 터미널 창을 띄운다.
- 토큰·주소는 `bin/notify` 와 같은 해석이다(`config.cli_token` — env `WATCHDOG_TOKEN` → … → `~/.watchdog/token`, 주소는
  env `WATCHDOG_OPS` → `config.OPS_SVC_BASE`). 요청은 `config.cli_request` 로 친다.
- 관제소 모듈은 `watchdog` 명령의 자리에서 찾는다(`lib/wdtree.py`, 다른 훅과 같다).

시험용 env: `PERM_ASK_POLL_SEC`(폴링 간격, 기본 3 · 카드 1), `PERM_ASK_MAX_SEC`(훅 전체 상한, 기본 259230 — timeout
259260 보다 짧고 서버 `permask.MAX_TTL_SEC`(259200)보다 길게).
"""
import datetime
import json
import os
import re
import signal
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "lib"))

EVENT = "PermissionRequest"
REQ_TIMEOUT = 10
STOP_TIMEOUT = 2                # 멈춤 신호를 받고 닫는 요청의 시한 — 하네스가 곧 SIGKILL 을 보낼 수 있다
LEFT_SEC = 4.0                  # 등록부가 `waiting` 을 벗어난 채 이만큼 지나야 답한 것이다 — 줄 선 권한 창 둘 사이에 잠깐 벗어난다
PARENT = os.getppid()           # 이 훅을 부른 Claude 프로세스(`hooks.json` 의 `exec`)
MAX_SEND = 900 * 1024           # 관제소 본문 상한(1MB)보다 작게 — 넘으면 도구 입력을 잘라 보낸다
DENY_MSG = ("A person denied this on their phone: {reason}. "
            "Do not retry the same command; choose another way or report it.")
ASK_TOOL = "AskUserQuestion"    # 답을 받는 질문 카드 도구(이슈 #2112)
# Claude Code 가 사람 답 없이 스스로 거절한 도구 결과의 표지. 명령 출력이 같은 글을 품을 수 있어 오류 결과의 머리에서만 찾는다.
AUTO_DENY_MARK = "denied by a built-in Claude Code safety check"
AUTO_DENY_HEAD = 200
_AGENT_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")
# 첫 줄은 터미널을 보는 사람 몫이라 한국어다 — 하네스가 이 글을 `Error:` 머리로 터미널에 그대로 찍는다(이슈 #2391).
# 첫 줄 머리 `[관제소 질문 카드 마감]` 은 관제소(`transcript.late_card`)가 마감으로 닫힌 카드를 알아보는 표지다(`transcript.CARD_DEADLINE_MARKS`).
CARD_DEADLINE_MSG = ("[관제소 질문 카드 마감] 30분 동안 답이 없어 카드를 관제소 이슈 대화 화면에 남겼다 — 그 카드나 대화 글로 답하면 "
                     "세션이 이어 간다.\n"
                     "The user has not answered this question card yet. Do not wait for it: end this turn now. "
                     "The terminal does not show the card, so in your final message restate the question and every option "
                     "in plain text, then say the card stays on the issue's conversation screen (대화) in the console and "
                     "that a plain chat reply works too. Their answer will arrive as the next message from the console.")


def _env_sec(name, default):
    try:
        v = float(os.environ.get(name, ""))
        return v if v > 0 else default
    except ValueError:
        return default


def session_name(job_dir, sid):
    """세션 이름 — `state.json` 의 `name`, 없으면 `respawnFlags` 의 `--name` 다음 값, 없으면 id8."""
    try:
        with open(os.path.join(job_dir, "state.json"), encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        st = {}
    if isinstance(st, dict):
        name = st.get("name")
        if isinstance(name, str) and name.strip():
            return name.strip()
        flags = st.get("respawnFlags")
        if isinstance(flags, list):
            for i, v in enumerate(flags[:-1]):
                if v == "--name" and isinstance(flags[i + 1], str) and flags[i + 1].strip():
                    return flags[i + 1].strip()
    return (sid or "")[:8]


def decision(behavior, reason=""):
    d = {"behavior": behavior}
    if behavior == "deny":
        d["message"] = DENY_MSG.format(reason=reason.strip() or "(no reason given)")
    return {"hookSpecificOutput": {"hookEventName": EVENT, "decision": d}}


def _card_answers(obj):
    """서버 응답의 카드 답 — 비지 않은 dict 일 때만, 아니면 None."""
    got = obj.get("answers") if isinstance(obj, dict) else None
    return got if isinstance(got, dict) and got else None


def _answer_of(obj, tool_input=None):
    """서버 응답 → 낼 결정(dict) 또는 None. 상태가 정확히 `allow`·`deny` 일 때만 결정이다. `allow` 에 카드 답
    (`answers`)이 실려 있으면 도구 입력에 그 답을 더해 `updatedInput` 으로 낸다."""
    if not isinstance(obj, dict):
        return None
    state = obj.get("state")
    if state == "allow":
        answers = _card_answers(obj)
        if answers is not None and isinstance(tool_input, dict):
            return {"hookSpecificOutput": {"hookEventName": EVENT, "decision": {
                "behavior": "allow", "updatedInput": {**tool_input, "answers": answers}}}}
        return decision("allow")
    if state == "deny":
        reason = obj.get("reason")
        return decision("deny", reason if isinstance(reason, str) else "")
    return None


def _deadline(start, obj, cap):
    """기다림을 끝낼 monotonic 시각 — 서버의 `ttl_sec`(상대값이라 시계 차에 안 흔들린다), 없으면 `expires_at`(로컬
    시각), 그리고 훅 상한 중 이른 쪽."""
    left = None
    ttl = obj.get("ttl_sec")
    if isinstance(ttl, (int, float)) and not isinstance(ttl, bool):
        left = float(ttl)
    else:
        try:
            exp = datetime.datetime.strptime(str(obj.get("expires_at")), "%Y-%m-%dT%H:%M:%S")
            left = (exp - datetime.datetime.now()).total_seconds()
        except (TypeError, ValueError):
            pass
    if left is None:
        left = 0.0
    return min(start + cap, time.monotonic() + max(0.0, left))


def _size(path):
    try:
        return os.path.getsize(path)
    except (OSError, TypeError, ValueError):
        return None


def _scan_answer(path, offset, questions):
    """`path` 의 `offset` 바이트 뒤 온전한 줄(끝 줄바꿈까지)을 읽어 `(찾았나, 다음 offset)`. 반쯤 쓰인 끝 줄은 다음에
    다시 읽는다. 못 읽으면 `(False, offset)`."""
    try:
        with open(path, "rb") as f:
            f.seek(offset)
            data = f.read()
    except (OSError, TypeError, ValueError):
        return False, offset
    cut = data.rfind(b"\n") + 1
    for line in data[:cut].splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        res = row.get("toolUseResult") if isinstance(row, dict) and row.get("type") == "user" else None
        if (isinstance(res, dict) and res.get("questions") == questions
                and isinstance(res.get("answers"), dict) and res["answers"]):
            return True, offset + cut
    return False, offset + cut


def card_answered(path, offset, questions):
    """`path` 의 `offset` 바이트 뒤 줄 가운데 `type == "user"` 이고 `toolUseResult.questions == questions` 이며
    `toolUseResult.answers` 가 비지 않은 행이 있나 — 터미널에서 카드에 먼저 답했다. `offset` 은 훅이 시작할 때 기록의
    크기다(사건 순서 = 파일 순서, 시각은 비교하지 않는다). 못 읽으면 False."""
    return _scan_answer(path, offset, questions)[0]


def call_log(data):
    """이 요청의 도구 호출이 적히는 기록 파일 — 본 세션은 `transcript_path`, subagent(`agent_id`)는 그 옆 폴더의
    `subagents/agent-<agent_id>.jsonl`. 꼴이 아니면 None."""
    path, agent = data.get("transcript_path"), data.get("agent_id")
    if not isinstance(path, str) or not path.endswith(".jsonl"):
        return None
    if not agent:
        return path
    if not isinstance(agent, str) or _AGENT_ID_RE.fullmatch(agent) is None:
        return None
    return os.path.join(path[:-len(".jsonl")], "subagents", f"agent-{agent}.jsonl")


def _auto_denied(block):
    """도구 결과 블록이 Claude Code 의 자동 거절인가."""
    if block.get("is_error") is not True:
        return False
    text = block.get("content")
    if isinstance(text, list):
        text = next((b["text"] for b in text if isinstance(b, dict) and isinstance(b.get("text"), str)), "")
    return isinstance(text, str) and AUTO_DENY_MARK in text[:AUTO_DENY_HEAD]


class CallWatch:
    """기록에서 이 요청의 도구 호출이 끝났나를 본다. PermissionRequest 입력에는 호출 id 가 없어 이름과 입력이 같은 `tool_use` 를
    모두 후보로 잡고, 훅이 시작할 때의 파일 크기(`start`)로 앞뒤를 가른다(사건 순서 = 파일 순서).

    끝났다 = 후보 하나라도 `start` 뒤에 `tool_result` 가 왔고, 결과 없는 후보가 안 남았다. 그래서 앞서 돈 같은 명령은 세지 않고,
    나란히 선 같은 호출 둘은 둘 다 끝나야 닫힌다. 결과 없이 버려진 옛 후보(세션이 꺼져 끊긴 호출)는 뒤에 새 assistant 메시지가 온
    것으로 가린다 — 결과가 다 와야 다음 메시지가 온다.

    새로 붙은 온전한 줄만 읽는다(기록은 수십 MB 다). 처음 한 번은 앞에서부터 훑는다 — 이 호출의 `tool_use` 는 훅보다 먼저 적힐 수도
    뒤에 적힐 수도 있다. 못 읽으면 아무것도 못 본 것이다."""

    def __init__(self, path, name, tool_input):
        self.path, self.name, self.input = path, name, tool_input
        self.start = _size(path) or 0
        self.offset = 0
        self.msg = None         # 마지막 assistant 메시지 id
        self.waiting = {}       # 결과를 기다리는 후보 id → 그 메시지 id
        self.why = None         # `start` 뒤에 온 마지막 결과의 까닭

    def _row(self, row, end):
        """한 줄을 먹는다. 호출은 `assistant` 줄, 결과는 `user` 줄만 본다 — 기록에는 같은 블록을 되담은 다른 줄
        (`api-request-blob`)도 있다."""
        msg = row.get("message") if isinstance(row, dict) else None
        blocks = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(blocks, list):
            return
        blocks = [b for b in blocks if isinstance(b, dict)]
        if row.get("type") == "assistant":
            self.msg = msg.get("id")
            for b in blocks:
                if (b.get("type") == "tool_use" and b.get("name") == self.name and b.get("input") == self.input
                        and isinstance(b.get("id"), str)):
                    self.waiting[b["id"]] = self.msg
        elif row.get("type") == "user":
            for b in blocks:
                if b.get("type") == "tool_result" and b.get("tool_use_id") in self.waiting:
                    del self.waiting[b["tool_use_id"]]
                    if end > self.start:
                        self.why = "denied" if _auto_denied(b) else "answered"

    def finished(self):
        """끝났으면 까닭(`answered`·`denied`), 아니면 None."""
        name = json.dumps(self.name).encode()
        try:
            with open(self.path, "rb") as f:
                f.seek(self.offset)
                for line in f:
                    if not line.endswith(b"\n"):
                        break                           # 반쯤 쓰인 끝 줄 — 다음에 다시 읽는다
                    self.offset += len(line)
                    # 풀 것은 assistant 줄(메시지 id)과 후보의 결과 줄뿐이다 — 큰 도구 결과 줄을 다 풀지 않는다
                    if (b'"assistant"' in line and (self.waiting or name in line)
                            or any(i.encode() in line for i in self.waiting)):
                        try:
                            self._row(json.loads(line), self.offset)
                        except (ValueError, TypeError):
                            continue
        except OSError:
            return None
        live = [i for i, m in self.waiting.items() if m == self.msg]
        return None if live else self.why


class DialogWatch:
    """본 세션의 권한 창이 닫혔나를 세션 등록부(`<Claude 설정 자리>/sessions/<pid>.json` 의 `status`)로 본다. `waiting` 을 한 번 본 뒤,
    `waiting` 아닌 상태가 `LEFT_SEC` 넘게 이어지면 닫힌 것이다(중간에 `waiting` 을 보면 처음부터 다시 잰다).

    설정 자리는 이 세션의 잡 폴더(`CLAUDE_JOB_DIR` = `<설정 자리>/jobs/<id8>`)에서 읽는다. 파일은 부모 pid 의 것이고, `sessionId` 가 이 세션이 아니면 그 id 로 찾는다. 하나로 안 정해지거나 못 읽으면 아무것도 못 본 것이다."""

    def __init__(self, job_dir, sid):
        cfg = os.path.dirname(os.path.dirname(os.path.abspath(job_dir)))
        self.dir, self.sid = os.path.join(cfg, "sessions"), sid
        self.path = os.path.join(self.dir, f"{PARENT}.json")
        self.found = False      # 파일을 찾았나 — 찾은 뒤에는 옮겨 가지 않는다(꺼진 프로세스가 남긴 같은 세션의 파일이 있을 수 있다)
        self.seen = False       # `waiting` 을 본 적 있나
        self.off = None         # `waiting` 을 벗어난 것을 처음 본 때 — None 이 아니면 아직 확실하지 않다

    def _read(self, path):
        """이 세션의 등록부 내용(dict), 아니면 None."""
        try:
            with open(path, encoding="utf-8") as f:
                row = json.load(f)
        except (OSError, ValueError):
            return None
        return row if isinstance(row, dict) and self.sid and row.get("sessionId") == self.sid else None

    def _status(self):
        row = self._read(self.path)
        if row is None and not self.found:
            try:
                names = [n for n in os.listdir(self.dir) if n.endswith(".json")]
            except OSError:
                return None
            mine = [p for p in (os.path.join(self.dir, n) for n in names) if self._read(p) is not None]
            if len(mine) != 1:
                return None
            self.path = mine[0]
            row = self._read(self.path)
        if row is None:
            return None
        self.found = True
        st = row.get("status")
        return st if isinstance(st, str) and st else None

    def closed(self):
        st = self._status()
        self.seen = self.seen or st == "waiting"
        if not self.seen or st in (None, "waiting"):
            self.off = None
            return False
        now = time.monotonic()
        if self.off is None:
            self.off = now
        return now - self.off >= LEFT_SEC


class StopGuard:
    """멈춤 신호 받이. 신호는 한 번만 먹는다 — 첫 신호에 나머지를 무시로 돌린다.

    `close`(요청을 닫는 함수)가 있으면 그 자리에서 닫고 출력 없이 프로세스를 끝낸다. 없거나(행을 만드는 중 — 응답이 와야 번호를
    안다) 이미 닫는 중이면(`busy`) `hit` 만 세우고 하던 요청을 마치게 둔다. 그래서 닫기가 두 번 나가지 않는다."""
    SIGNALS = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)

    def __init__(self):
        self.close = None
        self.busy = False
        self.hit = False

    def arm(self):
        for s in self.SIGNALS:
            signal.signal(s, self._on)

    def disarm(self):
        for s in self.SIGNALS:
            signal.signal(s, signal.SIG_IGN)

    def _on(self, *_):
        self.disarm()
        self.hit = True
        if self.close is None or self.busy:
            return
        try:
            self.close()
        finally:
            os._exit(0)                 # 하던 일로 돌아가지 않는다 — 읽어 둔 승인이 있어도 내지 않는다


def run(data, env=None, guard=None):
    """훅 본체 → 낼 출력(dict) 또는 None. 예외는 부르는 쪽(`main`)이 접는다. `guard`(`StopGuard`)를 주면 권한 요청을 만들기 직전에
    건다 — 걷는 것은 부르는 쪽이 출력 직전에 한다."""
    env = os.environ if env is None else env
    job = (env.get("CLAUDE_JOB_DIR") or "").strip()
    if not job or not isinstance(data, dict):
        return None
    start = time.monotonic()
    tool_name = data.get("tool_name") or ""
    tool_input = data.get("tool_input")
    card = tool_name == ASK_TOOL
    tpath = data.get("transcript_path") if card and isinstance(data.get("transcript_path"), str) else None
    offset = (_size(tpath) or 0) if tpath else 0      # 이 뒤에 붙는 줄만 터미널 답이다(사건 순서 = 파일 순서)
    questions = tool_input.get("questions") if isinstance(tool_input, dict) else None
    log = None if card else call_log(data)
    watch = CallWatch(log, tool_name, tool_input) if log else None
    poll = _env_sec("PERM_ASK_POLL_SEC", 1.0 if card else 3.0)
    cap = _env_sec("PERM_ASK_MAX_SEC", 259230.0)
    import wdtree
    tree = wdtree.tree()
    if not tree:
        return None
    sys.path.insert(0, tree)
    import config
    token, base = config.cli_token()
    if not token or not base:
        return None
    src = (token, base)

    def call(path, body=None, timeout=REQ_TIMEOUT):
        with config.cli_request("perm-ask", path, data=body, method="POST" if body is not None else "GET",
                                headers={"Content-Type": "application/json"} if body is not None else None,
                                timeout=timeout, resolved=src) as r:
            return json.loads(r.read().decode("utf-8"))

    sid = data.get("session_id") if isinstance(data.get("session_id"), str) else ""
    fields = {"session_id": sid, "session_name": session_name(job, sid),
              "agent_type": data.get("agent_type") or "", "cwd": data.get("cwd") or "",
              "tool_name": tool_name, "tool_input": tool_input}
    if card:
        fields["can_answer"] = True
    else:
        fields["watch"] = 1
    body = json.dumps(fields, ensure_ascii=False).encode("utf-8")
    if len(body) > MAX_SEND:
        fields["tool_input"] = json.dumps(fields["tool_input"], ensure_ascii=False)[:MAX_SEND // 2]
        body = json.dumps(fields, ensure_ascii=False).encode("utf-8")
    if guard is None:
        guard = StopGuard()             # 시험이 본체만 부른다 — 프로세스의 신호를 건드리지 않는다
    elif not card:
        guard.arm()
    try:
        made = call("/api/perm", body)
        rid = int(made["id"])
    except Exception:  # noqa: BLE001 — 만들지 못했으면 지금처럼 터미널 창
        return None
    # 기다리나 — `wait`(폰 알림이 갔거나 이슈 패널이 답할 카드), 없으면(옛 콘솔) `notified`
    wait = made.get("wait") if "wait" in made else made.get("notified") is not False
    if not wait:
        return None

    def give_up():
        """멈춤 신호 — 기록을 한 번 더 보고 짧게 닫는다. 하던 훑기 가운데 신호가 왔을 수 있어 새로 훑는다."""
        why = None
        if watch:
            again = CallWatch(log, tool_name, tool_input)
            again.start = watch.start
            try:
                why = again.finished()
            except Exception:  # noqa: BLE001 — 못 봤으면 그만 기다리는 것만 알린다
                pass
        call(f"/api/perm/{rid}/terminal", json.dumps({"why": why or "gone"}).encode("utf-8"), STOP_TIMEOUT)

    if not card:
        guard.close = give_up
        if guard.hit:                   # 만드는 중에 신호가 왔다
            give_up()
            return None

    dialog = None if card or data.get("agent_id") else DialogWatch(job, sid)

    def already_done():
        """기다릴 것이 없어졌으면 까닭을 실어 요청을 닫고 참 — 아무것도 내지 않는다."""
        if card:
            return False
        why = watch.finished() if watch else None
        if why is None and os.getppid() != PARENT:
            why = "gone"
        if why is None and dialog and dialog.closed():
            why = "answered"
        if why is None:
            return False
        guard.busy = True
        try:
            call(f"/api/perm/{rid}/terminal", json.dumps({"why": why}).encode("utf-8"))
        except Exception:  # noqa: BLE001 — 못 닫아도 맥박이 끊겨 닫힌 것으로 읽힌다
            pass
        return True

    def settle(got):
        """서버의 답 → 낼 답. 이미 끝난 호출이면 None(관제소에는 늦었다고 알렸다). 등록부가 막 `waiting` 을 벗어났으면 정해질 때까지 본다."""
        while got is not None and not card:
            if already_done():
                return None
            if dialog is None or dialog.off is None:
                break
            time.sleep(min(poll, 1.0))
        return got

    def hand_out(got):
        """`settle` 을 지난 답 → 낼 답. 승인은 작업 허가가 살아 있을 때만 낸다(이슈 #20676) — 이 호출은 PreToolUse 의 문을 이미
        지났다. 기다렸으면 그사이 끝난 호출인지 다시 본다. 훅의 상한까지 안 풀리면 아무것도 내지 않는다(터미널 창이 남는다)."""
        while True:
            got = settle(got)
            if got is None or got["hookSpecificOutput"]["decision"]["behavior"] != "allow":
                return got
            try:
                import permit
            except ImportError:         # 배포 도중 `lib` 이 없다 — 허가를 모르는 옛 훅처럼 낸다
                return got
            how = permit.wait(sid=sid, tool=tool_name, limit=min(permit.HOLD_SEC, start + cap - time.monotonic()),
                              stop=lambda: already_done() or os.getppid() != PARENT)
            if how == permit.PASS:
                return got
            if how != permit.WAITED:
                return None

    card_wait = card and made.get("wait") is True      # 이슈 카드 — 마감에 턴을 끝내라는 deny 를 낸다
    end = _deadline(start, made, cap)
    if already_done():                  # 첫 잠 앞에서도 본다 — 권한 창이 곧바로 닫히면 `waiting` 을 못 본 채 지나간다
        return None
    while True:
        left = end - time.monotonic()
        if left <= 0:
            break
        time.sleep(min(poll, left))
        if tpath:
            seen, offset = _scan_answer(tpath, offset, questions)
            if seen:    # 터미널에서 먼저 답했다 — 행을 닫고 아무것도 내지 않는다
                try:
                    call(f"/api/perm/{rid}/terminal", b"")
                except Exception:  # noqa: BLE001
                    pass
                return None
        if already_done():
            return None
        try:
            got = _answer_of(call(f"/api/perm/{rid}"), tool_input)
        except Exception:  # noqa: BLE001 — 일시 실패는 건너뛰고 다음 차례에 다시 친다
            continue
        if got is not None:
            return hand_out(got)
    try:
        closed = call(f"/api/perm/{rid}/expire", b"")
    except Exception:  # noqa: BLE001
        return None
    if not card_wait:
        return hand_out(_answer_of(closed))
    if isinstance(closed, dict) and closed.get("state") == "allow" and _card_answers(closed) is None:
        try:    # 마감 직전 패널 답이 이겼다 — 마감 응답엔 답이 없어 한 번 더 읽는다
            closed = call(f"/api/perm/{rid}")
        except Exception:  # noqa: BLE001
            pass
    if isinstance(closed, dict) and closed.get("state") == "allow" and _card_answers(closed) is not None:
        return hand_out(_answer_of(closed, tool_input))
    return {"hookSpecificOutput": {"hookEventName": EVENT,
                                   "decision": {"behavior": "deny", "message": CARD_DEADLINE_MSG}}}


def main():
    try:
        data = json.load(sys.stdin)
        guard = StopGuard()
        out = run(data, guard=guard)
        if guard.close is not None:
            guard.disarm()              # 여기부터는 답을 낸다 — 앞에 온 신호는 이미 닫고 끝났다
    except BaseException:  # noqa: BLE001 — 훅 실패가 세션을 막거나 대신 답하면 안 된다
        return 0
    if out is not None:
        sys.stdout.write(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
