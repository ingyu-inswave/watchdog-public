"""저장하기 앞에서 비밀값을 막는 문(이슈 #20765) — 콘솔에 오는 모든 POST 의 길 표, 훑기, 승인 기억, 막힌 뒤의 안내.

`console._do_post` 가 본문을 라우트에 넘기기 앞에서 `scan` 을 한 번 부른다. 라우트마다 넣으면 새 라우트가 빠뜨린다. 길 표(`ROUTES`·
`PLUGIN_ROUTES`)는 길마다 「훑는다」와 「안 훑는다(까닭)」 가운데 하나이고, 표에 없는 길은 훑는다. 새 길을 표에 안 적으면
`tests/test_secretgate.py` 가 진다. 설계 `specs/2026-12-28-secret-gate-20765-design.md` 3·4절.

- 규칙은 `teampromote._secret_rules()` 하나다. 헛걸림 빼기(`_noise`)는 여기에만 둔다 — 사람 눈 없이 팀으로 올리는 문은 느슨해지지 않는다.
- **걸린 값은 어디에도 싣지 않는다.** `Hit`·`payload`·`message`·`page_html`·오류 글에는 자리, 줄 번호, 종류뿐이다. 자리로 쓰는 칸 이름과
  파일 이름도 온 글이라, 칸 이름은 소문자 낱말만 쓰고 파일 이름은 그 자체가 걸리면 싣지 않는다.
- 규칙을 못 읽으면 `scan` 이 None 이다. 부르는 쪽은 저장하고 알린다 — 관제소 전체의 쓰기가 멈추는 쪽이 더 나쁘다.
- 승인은 사람 손만 남기고 사람 손에만 듣는다. 그 판정(`tracker.by_hand_now`)은 부르는 쪽이 한다.
"""
import codecs
import collections
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import sys
import threading
import time
import urllib.parse

import auth
import issue_file
import launchmode
import secretask
import teampromote
import tracker
import ui

Hit = collections.namedtuple("Hit", "where line kind name")
# `line` 은 1부터 센 줄이다. 파일째로 걸린 것(비밀 키 파일, 이진 키 저장소)과 파일 이름은 0 — 줄을 말하지 않는다.
Found = collections.namedtuple("Found", "hits sum binary")
_CLEAN = Found((), "", False)

ALLOW_TTL = 600                              # 「그대로 저장」을 기억하는 초
SCAN_MAX = 16 * 1024 * 1024                  # 글 하나에서 훑는 상한 — 규칙 전부가 여기에 로그 6.6초, 파이썬 소스 12.6초(CPU) 든다
RULES_TTL = 60                               # 규칙(이 PC 의 실제 비밀값 포함)을 다시 읽는 초
HITS_MAX = 20                                # 글 하나에서 화면에 말하는 자리 수. `sum` 은 걸린 것 전부로 짓는다
HAND_WHY = "사람이 먼저 넣는 값"

# ── 길 표 ─────────────────────────────────────────────────────────────
SELF_WHY = "치는 동안 오는 초안이라 묻지 않는다 — 저장하기 앞에서 `talkdraft` 가 `scan_parts` 로 스스로 훑는다"
# (까닭, 길들) — 까닭이 비면 훑는다. `<이름>` 은 한 토막, 끝의 `*` 는 그 아래 전부다. 글자 그대로인 줄이 먼저 맞는다.
ROUTES = (
    ("비밀값을 넣고 꺼내는 길이다", "/secret/* /api/secret/take"),
    ("통화 조각은 소리라 디스크에 안 남고, 걸기와 버튼은 번호뿐이다", "/call/up/<cid>/<seq> /call/start /call/act/<cid>"),
    ("설정 값은 이슈에 남지 않고, 알림 주소 같은 비밀값을 받는 칸이 있다", "/settings/*"),
    ("단축키 설정과 쓴 날의 기록이다", "/keys/*"),
    ("기기와 토큰을 등록하는 길이다", "/device /api/door/* /api/tooltoken/*"),
    ("터미널을 허락하는 길이다 — 공개 열쇠와 난수, 한 번 쓰는 여섯 자리와 기기 이름뿐이고 이슈에 남지 않는다", "/term/pair/* /api/term/*"),
    ("터미널의 글은 브라우저가 잠가 보내 훑을 수 없고, 이슈에도 로그에도 남지 않는다", "/term/open /term/up/<채널>"),
    ("모바일 앱의 상태 보고와 녹음·사진 조각이다", "/api/app/* /app/share/sent"),
    ("사진 바이트와 넣을 자리의 번호뿐이라 글이 없다", "/app/share/photo/<pid> /app/share/photo/<pid>/<n>"),
    ("세션 도구 호출의 사본이라 막으면 권한 요청이 사라진다", "/api/perm /api/perm/*"),
    ("소스 diff 가 들어 오탐이 많고, 팀으로 올릴 때 따로 훑는다", "/issues/<id>/report"),
    ("저장소에 이미 든 글이다", "/issues/<id>/commits"),
    ("등록한 서버가 받을 글이라 관제소에 남지 않는다", "/show/*"),
    # `/issues/<id>/talk/<op>` 보다 앞에 둔다 — `<>` 든 줄은 앞에 적힌 것이 이긴다
    (SELF_WHY, "/issues/<id>/talk/draft /issues/<id>/talk/draft/file /issues/<id>/talk/draft/move"),
    ("글이 없는 길이다 — 번호, 차례, 켜고 끄기뿐이다",
     "/scope /code/seen/undo /code/seen/mark /code/fetch /team/sync /relay/on /relay/off /usage/clear /usage/pace"
     " /notifications/read /notifications/pref /talk/slot /talk/drawer /issues/<id>/talk/seen /issues/<id>/talk/pair-seen /issues/<id>/talk/<op> /issues/<id>/watch /here/<id>/stop"
      " /customers/<id>/* /proof-ask/<id> /issues/reorder /issues/pin-order /decisions/seen /repos/check /update/check /api/merge/<id>/bump /api/guard/* /api/coord/*"),
    # ── 여기부터 훑는다 ──
    ("",
     # 이슈 — 본문, 로그, 결정, 장부, 첨부, 대화
     "/issues/new /issues/merge /issues/mine-add /issues/scan-act /issues/merge-launch /issues/owner-propose-launch /issues/<id>"
     " /issues/<id>/state /issues/<id>/set /issues/<id>/next /issues/<id>/date /issues/<id>/sched /issues/<id>/archive"
     " /issues/<id>/unarchive /issues/<id>/delete /issues/<id>/log /issues/<id>/log/* /issues/<id>/session /issues/<id>/session/kill"
     " /issues/<id>/attach-form /issues/<id>/followup /issues/<id>/parent /issues/<id>/dep /issues/<id>/reinterpret"
     " /issues/<id>/milestone-launch /issues/<id>/split /issues/<id>/pin /issues/<id>/move /issues/<id>/week /issues/<id>/promote"
     " /issues/<id>/promote-ask /issues/<id>/approve-ask /issues/<id>/settle /issues/<id>/said /issues/<id>/secret-ask /issues/<id>/proof-ask /issues/<id>/req /issues/<id>/merge-rollback"
     " /issues/<id>/owner /issues/<id>/summary /issues/<id>/seen /issues/<id>/resv /issues/<id>/recheck /issues/<id>/asker"
     " /issues/<id>/lower /issues/<id>/restore /issues/<id>/decided /issues/<id>/wait-decision /issues/<id>/ask-turn"
     " /issues/<id>/ask-draft /issues/<id>/report/<id>/delete /issues/<id>/file /issues/<id>/file/<id>/note"
     " /issues/<id>/file/<id>/delete /issues/<id>/close /issues/<id>/attach /issues/<id>/spawn /issues/<id>/handoff /issues/<id>/scope"
     " /issues/<id>/req-check /issues/<id>/ledger /issues/<id>/secretary-ledger /issues/<id>/milestone /issues/<id>/pan"
     " /issues/<id>/dispose /issues/<id>/approve /issues/<id>/merge-request /issues/<id>/owner-hint /issues/<id>/repo"
     " /issues/<id>/relay-now /issues/<id>/sessionchat /issues/<id>/sessionchat/* /issues/<id>/decisions/accept-proposals"
     " /issues/<id>/decisions/answers /api/issues/* /decisions/<id>/answer /decisions/<id>/reopen /decisions/<id>/defer"
     " /decisions/<id>/flip"
     # 대화, 조수, 여기서 묻기, 세션 띄우기
     " /talk/new /talk/open /talk/<id>/<op> /secretary/start /secretary/<id>/<op> /here/ask /claude-run /sessions/launch /sessions/stop"
     " /sessions/cleanup /code-inbox/send /pending /op /rules/fix /field/start /api/field/start /api/connect/start /api/secretary/start"
     " /asks/draft/* /perm/*"
     # 인박스, 마킹, 프로젝트, 할 일, 배치, 머지
     " /inbox/new /inbox/mark /inbox/team-marks /inbox/<id>/add /inbox/<id>/group /inbox/<id>/delete /inbox/<id>/promote"
     " /inbox/<id>/launch /mark/add /mark/op /projects/new /projects/<key>/brief /projects/<key>/file /projects/<key>/file/<id>/note"
     " /projects/<key>/file/<id>/delete /projects/<key>/edit /projects/<key>/context /projects/<key>/revert /projects/<key>/milestone"
     " /projects/<key>/milestone/delete /projects/<key>/milestone/date /projects/<key>/person /projects/<key>/person/delete"
     " /projects/<key>/delete /customers/save /todos/done /todos/undone /delegate/* /team/held /batch/new /batch/team/* /batch/timer/* /batch/<id>/toggle"
     " /batch/<id>/run /batch/<id>/schedules /batch/<id>/delete /merge/auto /merge/push /merge/resume /merge/<id>/run /merge/<id>/cancel"
     " /merge/<id>/approve /merge/<id>/retry /merge/<id>/dismiss /merge/<id>/kick /merge/<id>/bump /merge/<id>/repair"
     " /merge/<id>/uncertain-clear"
     # 저장소와 PC, 보여 주기, 검색 기록, 바깥 도구와 명령의 끝점
     " /settings/term/save /repos/find /repos/preview /repos/add /repos/bind /repos/enable /repos/off /repos/disable /repos/project /repos/default /repos/pc"
     " /repos/lay /repos/lay-stop /repos/home /repos/move /repos/live /pc/move /show /offsite/* /search/open /o/remote-view/*"
     " /api/notify /api/repos/* /api/show/* /api/tool/* /api/pcs/* /api/gather/* /api/steward/*"),
)
# 플러그인의 길 — 끈 관제소에도 줄은 남는다. 접두로 적는다.
PLUGIN_ROUTES = (
    ("디비 접속 비밀번호와 질의를 받는 화면이다", "/dbbench/*"),
    ("브라우저 알림 구독 열쇠를 받는다", "/webpush/*"),
    # 회의록과 메모 올리기는 사람의 붙여넣기 폼만 훑는다 — 자동 수거가 보낸 전사는 `_intake` 가 뺀다
    ("", "/gitbench/* /push-gate/* /chat/* /calendar/* /briefing/* /memo /assist/* /thoughts/* /meetings/* /memos/* /photos/*"),
)


_INTAKE_PATHS = ("/meetings/upload", "/memos/upload")


def _intake(path, fields):
    """녹음 자동 수거가 보낸 전사인가 — 막으면 다시 보내도 또 막혀 그 녹음의 글이 사라진다. 수거기는 `source=audio` 나 `source=file` 로
    보내고, 사람의 폼은 붙여넣으면 `paste`(없으면 받는 쪽이 그렇게 읽는다), 파일을 고르면 `file` 에 `hand=1` 을 함께 보낸다."""
    if path not in _INTAKE_PATHS:
        return False
    got = {name: text for name, text, _again in fields}
    return got.get("source", "paste") != "paste" and got.get("hand") != "1"


def pattern_re(line):
    """표의 줄 하나 → 정규식."""
    out = re.sub(r"<[^>]+>", "[^/]+", re.escape(line))
    return re.compile(out[:-2] + ".+" if line.endswith("*") else out)


def _table(rows):
    return [(line, why) for why, lines in rows for line in lines.split()]


_LITERAL = {line: why for line, why in _table(ROUTES + PLUGIN_ROUTES) if "<" not in line and not line.endswith("*")}
_SHAPED = [(pattern_re(line), why) for line, why in _table(ROUTES + PLUGIN_ROUTES) if line not in _LITERAL]


def classify(path):
    """표의 까닭(훑는 길은 ''), 표에 없는 길이면 None."""
    if path in _LITERAL:
        return _LITERAL[path]
    return next((why for rx, why in _SHAPED if rx.fullmatch(path)), None)


def skip_reason(path):
    """훑지 않는 길이면 까닭, 훑으면 ''. 표에 없는 길은 훑는다."""
    return classify(path) or ""


# ── 규칙 ──────────────────────────────────────────────────────────────
_LOCK = threading.Lock()
_rules_at = (None, ())                       # (읽은 시각, 규칙)
_error = ""


def last_error():
    """마지막으로 규칙을 읽을 때 못 읽은 까닭, 읽었으면 ''."""
    return _error


def reset():
    """기억한 규칙, 까닭, 승인을 비운다(시험)."""
    global _rules_at, _error
    with _LOCK:
        _rules_at, _error = (None, ()), ""
        _allowed.clear()


def _rules():
    """규칙 — `RULES_TTL` 동안 기억한다(실제 비밀값 파일을 요청마다 읽지 않는다). 못 읽으면 None 이고 다음 부름이 다시 읽는다."""
    global _rules_at, _error
    at, rules = _rules_at
    now = time.monotonic()
    if at is not None and now - at < RULES_TTL:
        return rules
    rules, _error = _read_rules()
    if rules is not None:
        rules = [(name, _QUICK.get(name, rx)) for name, rx in rules]
        _rules_at = (now, rules)
    return rules


def _read_rules():
    """규칙 파일과 이 PC 의 비밀값을 지금 읽는다 → (규칙, ''), 못 읽으면 (None, 까닭)."""
    try:
        return teampromote._secret_rules(), ""
    except Exception as e:  # noqa: BLE001 — 규칙 파일 없음, 깨진 값 파일 모두 「못 읽었다」다. 글은 값을 담을 수 있어 종류만 적는다
        return None, f"비밀값 규칙을 읽지 못했다: {type(e).__name__}"


def rules_problem():
    """지금 규칙이 안 읽히면 까닭, 읽히면 '' — 자체 점검(`selfcheck`)이 묻는다. 콘솔과 다른 프로세스라 `last_error` 를 못 본다."""
    return _read_rules()[1]


# scrub 의 규칙 둘은 이어진 긴 글(base64url, `a.a.a…`)에서 시작 자리마다 끝까지 다시 읽어 1MB 에 수십 초가 걸린다. 커밋 가림이라 그쪽은
# 두고 여기서만 앞 토막에 상한을 둔 꼴로 바꿔 돌린다. 걸리는 글이 같은지는 `tests/test_secretgate.py` 가 견준다
_QUICK = {
    "secret:discord-token": re.compile(r"[MNO][A-Za-z0-9_\-]{23,100}+\.[A-Za-z0-9_\-]{6}\.[A-Za-z0-9_\-]{27,}"),
    "secret:uri-password": re.compile(r"(\b[a-z][a-z0-9+.-]{0,63}+://[^\s:/@\"']{1,}:)(?!\[REDACTED)[^\s:/@\"']{1,}(@)"),
}

# 그 글자가 없으면 맞을 수 없는 규칙 — 소문자로 견준다. 큰 글에서 규칙 셋(16MB 에 1.3초)을 건너뛴다
_NEED = {"secret:uri-password": ("://",), "secret:jwt": ("eyj",), "secret:named-value": ("token", "secret", "key"),
         "secret:md-password": ("비밀번호", "비번", "패스워드", "암호", "passw", "pw")}
_KEY_RULES = ("secret:private-key", "secret:wg-privkey")
_PW_RULES = ("secret:cli-password", "secret:ko-password", "secret:md-password", "secret:uri-password")
_SEP = re.compile(r"^[ \t]*[=:][ \t]*")
_COUNT = re.compile(r"\d{1,6}(?:[/.]\d{1,6})*\.?")
_FORMAT = re.compile(r"(?:%(?:\(\w+\))?[sdr](?:[^\w%]+|$))+")
_HOLE = re.compile(r"\[[^\]]*\]|<[^>]*>|\{[^}]*\}|…+")
_MASKED = re.compile(r"\w{0,3}\*{3,}\w{0,3}|[xX]{4,}|[.•_-]{3,}")
_DOTTED = re.compile(r"[A-Za-z_$][\w$]*(?:\??\.[A-Za-z_$][\w$]*)+[,;)]*")
_WORD = re.compile(r"(?i:string|required|optional|none|null|nil|undefined|bool|boolean|integer|number|varchar|text|hidden|true|false)[,;?)]*")
_RESULT = re.compile(r"(?:PASS|PASSED|FAIL|FAILED|SKIP|SKIPPED|ERROR|REDACTED)[,;)]*")
_UUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
_ABS_PATH = re.compile(r"/(?:home|root|etc|usr|var|opt|srv|mnt|data|tmp|run|app|Users)/[\w./-]+")


def _kind(rule):
    """규칙 이름 → (사람이 읽는 종류, 미리 채울 이름)."""
    if rule in _KEY_RULES:
        return "비밀 키", "KEY_FILE"
    if rule in _PW_RULES:
        return "비밀번호", "PASSWORD"
    if rule == "secret:value":
        return "이 PC 의 비밀값", "SECRET"
    return "토큰", "TOKEN"


def _bare(value):
    """구분자와 따옴표를 뗀 값 — 규칙마다 `=` 나 여는 따옴표가 값 쪽에 붙기도 한다."""
    return _SEP.sub("", value).strip("\\'\"")


def _noise(rule, head, value, after=""):
    """헛걸림인가(설계 3절) — 비밀번호나 이름 붙은 값 자리에 선 견본과 코드. `after` 는 값 바로 뒤의 글이다."""
    v = _bare(value)
    if rule == "secret:named-value":
        return bool(_DOTTED.fullmatch(v) or "token" in head.lower() and _UUID.fullmatch(v)
                    or "key" in head.lower() and _ABS_PATH.fullmatch(v))
    if rule not in ("secret:cli-password", "secret:ko-password", "secret:md-password"):
        return False
    return (len(v) < 4 or any(rx.fullmatch(v) for rx in (_FORMAT, _HOLE, _MASKED, _DOTTED, _WORD, _RESULT))
            or head == "PASS" and _COUNT.fullmatch(v) is not None                          # 통과 수를 적은 `PASS` 와 숫자
            or head.endswith("-p") and re.fullmatch(r"[\d.]+", v) is not None and re.match(r":\d", after) is not None    # `-p8080:80`
            or rule == "secret:ko-password" and re.fullmatch(teampromote._secretshape().ALGORITHM + r"[^\w]*", v) is not None)   # `암호: AES-256-GCM`


# ── 본문 풀기 ─────────────────────────────────────────────────────────
_WHERE = {"title": "제목", "name": "이름", "body": "본문", "text": "글", "raw": "글", "msg": "글", "message": "글", "payload": "글",
          "answer": "답", "note": "메모", "memo": "메모", "comment": "메모", "prompt": "지시", "why": "까닭", "reason": "까닭",
          "url": "주소", "q": "검색어", "label": "이름"}
_FIELD = re.compile(r"[a-z][a-z_]{0,23}")
_FORM_NAME = re.compile(r"[\w.\-\[\]]{1,64}")
_FORM_HEAD = re.compile(r"[\w.\-\[\]]{1,64}=")
_TOKEN_IN_FORM = re.compile(r"((?:(?<=&)|^)token=)([^&\s]*)")
_TOKEN_IN_PART = re.compile(r'(^Content-Disposition: form-data; name="token"\r?\n\r?\n)([^\r\n]*)', re.M)
_ANSWERS = re.compile(r"d\d+_(text|note)")
_ANSWERS_PATH = re.compile(r"/issues/\d+/decisions/answers")


def _place(path, name):
    """칸 이름 → 사람 말. 모르는 칸은 칸 이름이고, 칸 이름답지 않으면(온 글일 수 있다) 「본문」이다."""
    m = _ANSWERS.fullmatch(name)
    if m:
        name = "answer" if m[1] == "text" else "note"
    elif name == "q" and path == "/here/ask":
        return "물음"
    elif name == "text" and path.startswith("/decisions/"):
        name = "answer"
    return _WHERE.get(name) or (name if _FIELD.fullmatch(name) else "본문")


def _json(text):
    """JSON 묶음이면 푼 것, 아니면 None."""
    if text.lstrip()[:1] not in ("{", "["):
        return None
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        return None


def _leaves(name, obj):
    """JSON 속 글과 수를 차례로 (칸 이름, 글)로. 목록 속은 목록의 칸 이름을 물려받는다."""
    stack = [(name, obj)]
    while stack:
        name, v = stack.pop()
        if isinstance(v, dict):
            stack += [(str(k), x) for k, x in reversed(v.items())]
        elif isinstance(v, list):
            stack += [(name, x) for x in reversed(v)]
        elif isinstance(v, str):
            yield name, v
        elif isinstance(v, int) and not isinstance(v, bool):
            yield name, str(v)


def _own_token(name, value):
    """폼에 늘 실리는 관제소 토큰인가. 이 PC 의 실제 비밀값 목록에 들 수 있어 빼지만, 맨 위 `token` 칸의 바로 그 값일 때만이다 —
    `token` 칸에 적은 남의 토큰은 걸려야 한다."""
    return name == "token" and auth.form_ok(value.encode("utf-8", "replace").decode())    # JSON 은 짝 없는 서로게이트를 실을 수 있다


def _loose(text):
    """폼도 JSON 도 아닌 글 — 덜 가린 폼이나 못 푼 multipart 일 수 있어 관제소 토큰만 걷는다."""
    def drop(m):
        return m[1] if auth.form_ok(m[2]) else m[0]
    if _FORM_HEAD.match(text):
        text = _TOKEN_IN_FORM.sub(drop, text)
    return _TOKEN_IN_PART.sub(drop, text)


def _pairs(text):
    """폼 꼴 글 → [(칸 이름, 글)]. 관제소 토큰은 뺀다."""
    return [(k, v) for k, v in urllib.parse.parse_qsl(text, keep_blank_values=True) if not _own_token(k, v)]


def _body_fields(ctype, body):
    """본문 → ([(칸 이름, 글, 되풀이인가)], [파일]). 되풀이는 앞의 글을 다르게 편 것이다. 명령은 날 글에도 폼 꼴 `Content-Type` 을 다니(urllib 의 기본값) 머리가 아니라 글의 꼴로 가른다."""
    if ctype.lstrip().lower().startswith("multipart/"):
        fields, files = issue_file.parse_multipart(body, ctype)
        if fields is not None:
            return [(k, v, False) for k, vs in fields.items() for v in vs if not _own_token(k, v)], files
    text = body.decode("utf-8", "replace")
    obj = _json(text)
    if obj is not None:
        if isinstance(obj, dict) and isinstance(obj.get("token"), str) and _own_token("token", obj["token"]):
            del obj["token"]
        return [(k, v, False) for k, v in _leaves("", obj)], []
    form = _pairs(text)
    if body.isascii() and not re.search(r"[\x00-\x20]", text) and "=" in text and all(_FORM_NAME.fullmatch(k) for k, _v in form):
        return [(k, v, False) for k, v in form], []
    # 날 글이다. 덜 가린 폼(`text=두 낱말`)일 수도 있어 칸 이름다운 것은 폼으로 푼 것도 뒤에 붙인다
    return [("", _loose(text), False), *((k, v, True) for k, v in form if _FORM_NAME.fullmatch(k))], []


def _fields(query, ctype, body):
    """질의와 본문의 글 칸 전부와 파일. 관제소 토큰은 뺀다(`_own_token`)."""
    got, files = _body_fields(ctype or "", body or b"")
    return got + [(k, v, False) for k, v in _pairs(query or "")], files


def token_of(ctype, body):
    """본문의 `token` 칸 — 폼, multipart, JSON. 없으면 ''. 걸린 요청이 쓰기 토큰을 들었는지 부르는 쪽이 잰다."""
    if (ctype or "").lstrip().lower().startswith("multipart/"):
        fields, _files = issue_file.parse_multipart(body, ctype)
        return (fields or {}).get("token", [""])[0]
    text = body.decode("utf-8", "replace")
    obj = _json(text)
    if isinstance(obj, dict):
        return obj["token"].encode("utf-8", "replace").decode() if isinstance(obj.get("token"), str) else ""
    return urllib.parse.parse_qs(text).get("token", [""])[0]


def _named(name, text):
    """이름이 비밀 낱말인 칸(`{"password": …}`)은 값만 봐서는 모르니 이름을 붙여 훑는다."""
    named = _FORM_NAME.fullmatch(name) and teampromote._secretshape().is_secret_name(name)
    return f"{name}={text}" if named else text


def _texts(path, fields):
    """훑을 글 [(자리, 글, 되풀이인가)]. 글로 실려 온 JSON(`payload`)은 푼 글이 자리를 더 잘 말하니 먼저 내고, 사람이 JSON 을 친
    것일 수도 있어 온 글 그대로도 낸다."""
    for name, text, again in fields:
        obj = _json(text)
        if obj is None:
            yield _place(path, name), _named(name, text), again
            continue
        for k, v in _leaves(name, obj):
            yield _place(path, k), _named(k, v), again
        yield _place(path, name), text, True


# ── 훑기 ──────────────────────────────────────────────────────────────
KEYSTORES = (".p12", ".pfx", ".jks", ".keystore", ".kdbx", ".ppk")    # 글이 아니라 이름으로 본다. `.pem` 은 인증서일 수 있어 내용으로 본다


_BOMS = ((codecs.BOM_UTF8, "utf-8"), (codecs.BOM_UTF32_LE, "utf-32-le"), (codecs.BOM_UTF32_BE, "utf-32-be"),
         (codecs.BOM_UTF16_LE, "utf-16-le"), (codecs.BOM_UTF16_BE, "utf-16-be"))


def _file_text(data):
    """첨부의 글, 글이 아니면 None. 윈도우가 만든 글이 많아 BOM, UTF-16(BOM 없이도), UTF-8, CP949 차례로 읽는다."""
    head = data[:SCAN_MAX]
    for bom, name in _BOMS:
        if data.startswith(bom):
            return head[len(bom):].decode(name, "replace")
    peek = data[:8192]
    even, odd = peek[::2].count(0), peek[1::2].count(0)
    if max(even, odd) > 4 * min(even, odd) and not data.startswith(teampromote._BINARY_MAGIC):    # NUL 이 한쪽 자리에 몰렸다 — 영문이 섞인 UTF-16
        return head.decode("utf-16-le" if odd > even else "utf-16-be", "replace")
    if teampromote._is_binary(data):
        return None
    try:
        return codecs.getincrementaldecoder("utf-8")().decode(head, len(data) <= SCAN_MAX)     # 상한에서 잘린 끝 글자는 봐준다
    except UnicodeDecodeError:
        return head.decode("cp949", "replace")


_TAIL = re.compile(r"\S{0,1024}")


class _Scan:
    """요청 하나를 훑는 동안 모으는 것."""

    def __init__(self, rules):
        self.rules, self.hits, self.pieces, self.values, self.binary = rules, [], set(), set(), False

    def matches(self, text):
        """[(값 시작, 끝, 규칙, 조각, 값)] — 글 차례로, 헛걸림은 뺀다."""
        text, low, out = text[:SCAN_MAX], None, []
        for rule, rx in self.rules:
            need = _NEED.get(rule)
            if need:
                low = text.lower() if low is None else low
                if not any(w in low for w in need):
                    continue
            for m in rx.finditer(text):
                head = (m.group(1) or "") if rx.groups else ""
                piece = m.group(0)
                value = piece[len(head):]
                if _noise(rule, head, value, text[m.end():m.end() + 2]):
                    continue
                piece += _TAIL.match(text, m.end())[0]   # 규칙이 값의 앞부분만 집기도 한다 — 뒤가 바뀌면 승인도 풀려야 한다
                if rule == "secret:private-key":         # 머리는 키마다 같다 — 승인이 다른 키에 듣지 않게 본문까지 조각에 넣는다
                    end = text.find("-----END", m.end())
                    piece = value = text[m.start():end if end >= 0 else None]
                out.append((m.start() + len(head), m.end(), rule, piece, _bare(value)))
        return sorted(out, key=lambda x: x[0])

    def text(self, where, text, *, again=False, part="text"):
        """글 하나. `again` 이면 앞에서 나온 값은 세지 않는다. `part` 는 `text`·`file`(파일 내용)·`name`(파일 이름)이다."""
        shown, last, line, at = 0, -1, 1, 0
        for start, end, rule, piece, value in self.matches(text):
            if again and any(v in value or value in v for v in self.values):    # JSON 글에서는 값 끝에 `\n` 같은 글자가 붙는다
                continue
            self.values.add(value)
            self.pieces.add((where, piece))
            if start < last or shown >= HITS_MAX:        # 한 값에 규칙 둘이 맞았거나 다 말하기에 많다
                continue
            line, at = line + text.count("\n", at, start), start
            last, shown = end, shown + 1
            whole = part == "name" or part == "file" and rule == "secret:private-key"
            self.hits.append(Hit(where, 0 if whole else line, *_kind(rule)))

    def file(self, f):
        name, data, where = f["filename"], f["data"], f["filename"]
        if self.matches(name):                           # 파일 이름에 값이 들었다 — 자리로 말하지 않는다
            self.text("파일 이름", name, part="name")
            where = "파일"
        if name.lower().endswith(KEYSTORES):
            self.binary = self.binary or not name.lower().endswith(".ppk")    # PuTTY 키는 글이라 값 화면이 받는다
            self.pieces.add((where, hashlib.sha256(data).hexdigest()))
            self.hits.append(Hit(where, 0, *_kind("secret:private-key")))
            return
        text = _file_text(data)
        if text is not None:
            self.text(where, text, part="file")


_SUM_KEY = secrets.token_bytes(32)


def _place_key(path, fields):
    """승인을 가르는 길. 결정 하나만 실은 `answers` 는 그 결정의 `/answer` 와 같은 자리다 — 대화 카드는 `/answer` 로 묻고(`web/deccard.js`), 화면을
    떠나면 `answers` 로 낸다. 결정이 둘 이상이면 온 길 그대로다."""
    if _ANSWERS_PATH.fullmatch(path):
        dids = [v for k, v, _again in fields if k == "d"]
        if len(dids) == 1 and dids[0].isdecimal():
            return f"/decisions/{dids[0]}/answer"
    return path


def _sum(path, pieces):
    """길과 걸린 조각의 지문. 화면과 기록에 실리는 글자라 이 프로세스만 아는 열쇠를 섞는다 — 짧은 비밀번호를 지문에서 되짚지 못한다."""
    h = hmac.new(_SUM_KEY, digestmod=hashlib.sha256)
    for piece in [(path,), *sorted(pieces)]:
        h.update(json.dumps(piece).encode("ascii"))
    return h.hexdigest()[:32]


def scan(path, query, ctype, body):
    """요청 하나 → `Found`. 안 걸렸거나 훑지 않는 길이면 `hits` 가 비고, 규칙을 못 읽으면 None 이다(`last_error`)."""
    if skip_reason(path):
        return _CLEAN
    if _rules() is None:                                 # 규칙이 없으면 본문을 풀지 않는다
        return None
    fields, files = _fields(query, ctype, body)
    if _intake(path, fields):
        return _CLEAN
    found = scan_parts(path, fields, files)
    if found is not None and found.hits:
        _parsed.last = (body, query, ctype, fields)      # 막힌 요청은 곧 `issue_of` 가 같은 본문을 묻는다
    return found


def scan_parts(path, fields, files=()):
    """이미 푼 칸 [(이름, 글, 되풀이인가)]과 파일 [{"filename", "data"}] → `scan` 과 같은 답. 길 표를 안 보니, 문이 안 훑는 길 가운데
    저장하기 앞에서 스스로 훑는 것(`SELF_WHY`)이 부른다."""
    rules = _rules()
    if rules is None:
        return None
    s = _Scan(rules)
    for where, text, again in _texts(path, fields):
        s.text(where, text, again=again)
    for f in files:
        s.file(f)
    if not s.hits:
        return _CLEAN
    return Found(tuple(s.hits), _sum(_place_key(path, fields), s.pieces), s.binary)


# ── 승인 ──────────────────────────────────────────────────────────────
_allowed = {}                                # `Found.sum` → 끝나는 시각


def allow(sum):
    """「비밀값이 아니다, 그대로 저장」 — `ALLOW_TTL` 초(10분) 동안, 같은 길의 같은 칸에서 같은 값들이 걸린 요청이 지나간다(둘레의 글은
    달라도 된다). 사람 손인지는 부르는 쪽이 먼저 본다."""
    now = time.monotonic()
    with _LOCK:
        for k in [k for k, until in _allowed.items() if until <= now]:
            del _allowed[k]
        _allowed[sum] = now + ALLOW_TTL


def allowed(sum):
    with _LOCK:
        return _allowed.get(sum, 0) > time.monotonic()


PASS_HEAD = "[검사 넘김]"                     # 대괄호 머리가 있어야 사람이 쓴 메모로 읽히지 않는다(`issues._log_undo_json`, `diagnose.MACHINE`)


def pass_line(found):
    """사람이 넘겨 저장한 뒤 이슈 로그에 남기는 한 줄."""
    kinds = list(dict.fromkeys(h.kind for h in found.hits))
    what = spots(found) if len(kinds) > 1 else f"{kinds[0]}, {spots(found)}"
    return f"{PASS_HEAD} 비밀값 검사를 사람이 넘겼다 — {' '.join(what.split())}"


# ── 어느 이슈인가, 값 카드를 만들 수 있나 ─────────────────────────────
_ISSUE_PATH = re.compile(r"/(?:api/)?(?:issues|secretary|talk)/([0-9]{1,12})(?:/.*)?")
_DECISION_PATH = re.compile(r"/decisions/([0-9]{1,12})/.*")
_parsed = threading.local()                   # 이 스레드가 마지막으로 막은 요청의 (본문, 질의, 꼴, 칸들)
_ISSUE_FIELDS = ("issue_id", "iid", "issue")


def _live(conn, iid):
    """이슈 번호 → 지금 번호(팀으로 올린 이슈면 새 번호), 없는 이슈면 None."""
    iid = teampromote.promoted_to(conn, iid) or iid
    return iid if tracker.get(conn, iid) is not None else None


def issue_of(conn, path, query, ctype, body):
    """이 요청이 어느 이슈의 것인가 — 길에 없으면 본문이나 질의의 칸에서 찾는다. 모르면 None."""
    m = _DECISION_PATH.fullmatch(path)
    if m:
        did = launchmode._current(conn, int(m[1]))
        d = teampromote.moved_decision(conn, did) or tracker.get_decision(conn, did)
        return d["issue_id"] if d is not None else None
    m = _ISSUE_PATH.fullmatch(path)
    if m:
        return _live(conn, int(m[1]))
    last = getattr(_parsed, "last", None)
    _parsed.last = None
    same = last is not None and last[0] is body and last[1:3] == (query, ctype)
    for name, text, _again in last[3] if same else _fields(query, ctype, body)[0]:
        if name in _ISSUE_FIELDS and re.fullmatch(r"#?[0-9]{1,12}", text.strip()):
            return _live(conn, int(text.strip().lstrip("#")))
    return None


_CREATES = ("/issues/new", "/talk/new", "/talk/open", "/inbox/new", "/inbox/mark", "/field/start", "/api/field/start", "/secretary/start")
_ADDED = re.compile(r"[?&]added=([0-9]{1,12})(?:[&#]|$)")
_LANDED = re.compile(r"/(?:issues|talk|secretary|inbox)/([0-9]{1,12})(?:[/?#]|$)")


def created_issue(path, location, answer):
    """이슈를 새로 만드는 길이 만든 번호 — 성공한 답의 `Location` 이나 JSON 에서 읽는다. 만드는 길이 아니거나 못 읽으면 None."""
    if path not in _CREATES:
        return None
    m = _ADDED.search(location) or _LANDED.search(location)
    if m:
        return int(m[1])
    obj = _json(answer)
    got = [obj.get(k) for k in ("issue", "id")] if isinstance(obj, dict) else []
    return next((n for n in got if isinstance(n, int) and not isinstance(n, bool)), None)


_WHY = {
    "new": "값을 빼고 이슈를 먼저 만든 뒤 그 이슈에서 넣는다",
    "closed": "닫힌 이슈라 값을 받지 못한다 — 이슈를 다시 연 뒤 넣는다",
    "ask": "팀원 요청 이슈는 값을 받지 못한다 — 일하는 이슈에서 넣는다",
    "binary": "글이 아닌 파일이라 값 화면이 받지 못한다 — 세션이 도는 PC 에 파일을 직접 놓는다",
}


def _refused(conn, iid):
    """그 이슈가 값을 못 받는 갈래(`closed`·`ask`), 받으면 ''."""
    if tracker.get(conn, iid)["state"] == "done":
        return "closed"
    return "ask" if tracker.is_ask(conn, iid) else ""


def _free_name(conn, iid, name):
    """값이 이미 든 이름은 덮지 않는다 — `PASSWORD`, `PASSWORD_2`, `PASSWORD_3` 차례로 빈 이름. 답을 기다리는 카드의 이름은 그대로다."""
    if secretask.filled_card(conn, iid, name) is None:
        return name
    m = re.fullmatch(r"(.+)_([0-9]{1,3})", name)
    base, n = (m[1], int(m[2])) if m else (name, 1)
    while True:
        n += 1
        tail = f"_{n}"
        got = base[:40 - len(tail)] + tail               # 이름은 40자까지다(`secretask.NAME_RE`)
        if secretask.filled_card(conn, iid, got) is None:
            return got


def place(conn, iid, found):
    """막힌 사람에게 「비밀값 화면에서 넣기」를 낼 수 있나. 못 내면 `why` 가 단추 자리에 설 한 줄이다."""
    name = found.hits[0].name
    iid = _live(conn, iid) if iid is not None else None
    can = "binary" if found.binary else "new" if iid is None else _refused(conn, iid) or "make"
    if can == "make":
        name = _free_name(conn, iid, name)
    return {"can": can, "issue": iid, "name": name, "why": _WHY.get(can, "")}


_MAKING = threading.Lock()


def make(conn, iid, name):
    """그 이슈에 값 카드를 만든다 → `(코드, {"did", "url"} | {"error"})`. 사람 손만. 같은 이름의 카드가 답을 기다리면 그 카드이고,
    값이 든 카드가 있으면 다음 이름이다. 커밋한다."""
    if not tracker.by_hand_now():
        return 403, {"error": secretask.HAND_ONLY}
    name = (name or "").strip()
    if refusal := secretask.ask_refusal(name, HAND_WHY):
        return 400, {"error": refusal}
    try:
        iid = _live(conn, iid)
        if iid is None:
            return 404, {"error": "없는 이슈다"}
        if why := _refused(conn, iid):
            return 409, {"error": _WHY[why]}
        with _MAKING:                                    # 두 번 눌러도 카드는 하나다
            did = secretask.open_card(conn, iid, name)
            if did is None:
                did = secretask.ask(conn, iid, _free_name(conn, iid, name), HAND_WHY)
    except sqlite3.Error as e:
        print(f"[secretgate] 값 카드를 만들지 못했다: {type(e).__name__}: {e}", file=sys.stderr)
        return 500, {"error": "값 카드를 만들지 못했다"}
    return 200, {"did": did, "url": f"{ui.base()}/secret/{did}"}


# ── 막힌 뒤의 글 ──────────────────────────────────────────────────────
_SAID_MAX = 3
_AS = {"비밀번호": "비밀번호로", "비밀 키": "비밀 키로", "토큰": "토큰으로", "이 PC 의 비밀값": "이 PC 의 비밀값으로"}


def spot(hit):
    """걸린 자리 하나를 사람 말로 — 「글 3번째 줄」, 줄이 없으면 자리만."""
    return f"{hit.where} {hit.line}번째 줄" if hit.line else hit.where


def spots(found):
    """걸린 자리들 — 셋까지 적고 나머지는 수로 말한다. 종류가 섞였으면 자리마다 종류를 단다."""
    mixed = len({h.kind for h in found.hits}) > 1
    said = list(dict.fromkeys(f"{spot(h)}({h.kind})" if mixed else spot(h) for h in found.hits))
    rest = len(said) - _SAID_MAX
    return ", ".join(said[:_SAID_MAX]) + (f" 외 {rest}곳" if rest > 0 else "")


def message(found):
    """사람과 명령이 읽는 한 줄."""
    whole = not found.hits[0].line
    what, then = ("파일", "그 파일을 빼고 다시 올린다") if whole else ("글", "값을 [가림] 으로 바꿔 다시 쓴다")
    return f"{_AS[found.hits[0].kind]} 보이는 {what}이 있어 저장하지 않았다 — {spots(found)}. {then}"


def payload(found, place):
    """화면이 읽는 JSON. `hits` 는 자리, 줄, 종류뿐이다."""
    return {"error": message(found),
            "secret_gate": {"sum": found.sum, "hits": [{"where": h.where, "line": h.line, "kind": h.kind} for h in found.hits], **place}}


def page_html(found, place, token):
    """스크립트 없는 폼이 막혔을 때의 화면. 온 글은 되돌리지 않는다 — 브라우저의 뒤로가 친 글을 든 폼으로 돌아간다.
    `payload` 를 `<script id="wd-secret-gate">` 에 함께 싣는다 — 이 길을 `fetch` 로 부른 화면(`web/secretgate.js`)이 읽는다."""
    data = json.dumps(payload(found, place), ensure_ascii=False).replace("<", "\\u003c")
    if place["can"] == "make":
        put = (f'<form method="post" action="{ui.base()}/secret/make">{ui.hidden("token", token)}{ui.hidden("issue", place["issue"])}'
               f'<label>세션에 넘길 이름 <input name="name" value="{ui.esc(place["name"])}" pattern="[A-Z][A-Z0-9_]*" maxlength="40"'
               ' autocapitalize="characters" autocomplete="off" spellcheck="false" required></label>'
               '<div class="btns"><button type="submit" class="btn sm">비밀값 화면에서 넣기</button></div></form>')
    else:
        put = f'<p>{ui.esc(place["why"])}</p>'
    hits = "".join(f"<li>{ui.esc(spot(h))} {ui.pill('bad', h.kind)}</li>" for h in found.hits)
    return ui.page(
        "비밀값",
        ui.alert("저장하지 않았다", message(found))
        + f'<div class="card"><ul>{hits}</ul>{put}'
        '<div class="btns"><button type="button" class="btn sm ghost" onclick="history.back()">고쳐 쓴다</button></div>'
        '<p>고쳐 쓰려면 브라우저의 뒤로로 돌아간다. 친 글이 그대로 있다.</p>'
        f'<form method="post" action="{ui.base()}/secret/allow">{ui.hidden("token", token)}{ui.hidden("sum", found.sum)}{ui.hidden("back", "1")}'
        '<div class="btns"><button type="submit" class="btn sm ghost">비밀값이 아니다, 그대로 저장</button></div></form>'
        '<p>그대로 저장을 고른 뒤 돌아가서 한 번 더 누르면 저장된다.</p></div>'
        f'<script type="application/json" id="wd-secret-gate">{data}</script>', private=True)


def allowed_page():
    """스크립트 없는 화면에서 「그대로 저장」을 고른 뒤 — 글은 앞의 폼에 있어 사람이 한 번 더 누른다."""
    return ui.page("비밀값", ui.alert("그대로 저장하기로 했다", f"친 글이 있는 화면으로 돌아가서 한 번 더 누르면 저장된다. {ALLOW_TTL // 60}분 안에 누른다.")
                   + '<div class="card"><p>브라우저의 뒤로를 두 번 누르면 그 화면이다.</p>'
                   '<div class="btns"><button type="button" class="btn sm" onclick="history.go(-2)">돌아간다</button></div></div>', private=True)
