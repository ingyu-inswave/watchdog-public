"""상자에서 콘솔로 넘기는 끝점 표(이슈 #20637, 설계서 5.3) — 표에 없으면 거절한다.

상자 안의 글은 믿지 않는다. 콘솔 토큰 하나면 이 관제소의 모든 일을 할 수 있으므로, 중계(`ar_relay`)는 상자가 보낸 요청을 그대로
넘기지 않고 여기서 읽어 낸 값으로 새로 짓는다(`plan` 의 `Call`). 판정과 짓기가 한 번의 읽기에서 나와야 둘이 다르게 읽는 틈이 없다.

끝점마다 칸의 허용 목록을 둔다. 콘솔의 끝점은 이슈 번호 말고도 다른 이슈(받은 이슈, 선행, 요건), 저장소, 다른 세션을 가리키는 칸을 받고,
글 속의 표지가 다른 이슈를 바꾸기도 한다(`[인계]` 줄의 번호는 기다리던 이슈의 선행을 옮긴다). 그래서 모르는 칸은 버리지 않고 거절한다.

새 이슈는 등록만 넘긴다(`POST /issues/new`, 위임 처분의 「등록만」, 새 번호를 따는 `handoff`, 이슈 #20643). 주소에 이슈가 없는 것은 `new=True` 인 줄뿐이고,
「사람이 띄울 판」과 구동기 표식, 태그와 팀 검사, 하루 상한은 저장소와 원장을 아는 콘솔이 한다(`disposition.box_*`). 만든 이슈는 이
세션에 붙지 않아 상자에서 다시 읽지 못한다.

세션을 띄울 수 있는 끝점(`launch=True`)은 그 발사가 API 로 갈 때만 넘긴다. 닫기도 여기 든다 — 다음 판을 이어 띄운다. 때를 정해 나중에
띄우는 길은 그때의 구동기를 지금 알 수 없어 거절한다.

독립 확인(이슈 #20731)은 청하기와 결과 묻기만 넘긴다. 사람이 읽고 누르는 화면(`/proof-ask/<결정>`)은 읽지도 누르지도 못한다. 캡처는 상자가 따로 못 받고
중계가 결과와 함께 놓는다(`ar_proof`).

`/side-run` 은 이 표에 없다. 콘솔이 아니라 중계가 답한다(`ar_side`).

순수 함수만 있다. DB 와 설정은 부르는 쪽이 `decision_issue`·`launches_api` 로 준다."""
import re
import urllib.parse
from typing import NamedTuple

MAX_TARGET = 48 * 1024          # 요청 줄의 주소 — 닫기 요약과 후속 제목이 질의로 온다(콘솔의 http.server 상한은 64KB)
TEXT_MAX = 1024 * 1024          # 글 본문 — 콘솔의 폼 상한보다 넉넉하다. 정본은 콘솔이 다시 잰다
FORM = "application/x-www-form-urlencoded"
TEXT = "text/plain; charset=utf-8"
HTML = "text/html; charset=utf-8"
TAR = "application/x-tar"
JSON = "application/json"
PROOF_MAX = 128 * 1024          # 항목표 — 콘솔의 상한(`issues.PROOF_ASK_MAX`)과 같다

Verdict = NamedTuple("Verdict", [("ok", bool), ("why", str)])


class Call(NamedTuple):
    """콘솔에 보낼 요청 — 상자가 보낸 바이트가 아니라 읽어 낸 값으로 새로 지은 것. `form` 이면 중계가 `token` 칸을 붙인다."""
    method: str
    path: str                   # 질의까지
    body: bytes
    ctype: str
    form: bool
    done302: bool               # 302 를 200 으로 바꿔 돌려준다(부르는 명령이 302 를 따라가 화면을 읽는 자리)
    timeout: int
    added: bool = False         # 302 의 주소에서 새 이슈 번호만 뽑아 `added=<번호>` 로 돌려준다
    proof: int = 0              # 0 이 아니면 그 이슈의 독립 확인 결과다. 중계가 상자에 놓고 답한다


class Rule(NamedTuple):
    query: frozenset = frozenset()
    form: "frozenset | None" = None         # None 이면 폼을 받지 않는다
    many: frozenset = frozenset()           # 되풀이해도 되는 칸
    raw: tuple = ()                         # 받는 본문 형식(첫째가 기본). 비면 본문이 없어야 한다
    me: str = ""                            # 이 세션의 id8 이어야 하는 질의 칸
    fill_me: bool = False                   # 그 칸이 비었으면 채운다
    launch: bool = False
    check: object = None                    # (Ask) -> 거절 까닭 또는 ""
    done302: bool = False
    timeout: int = 60
    max_body: int = TEXT_MAX
    no: "dict | None" = None                # 받지 않는 칸 → 대신 할 일을 말하는 까닭
    new: bool = False                       # 새 이슈를 만드는 주소 — 주소에 이슈가 없다
    added: bool = False
    proof: bool = False


class Ask(NamedTuple):
    n: int                      # 주소의 이슈 번호(없으면 0)
    q: dict                     # 질의와 폼의 칸(값 하나)
    text: str                   # raw 본문
    issues: frozenset


def _f(*names):
    return frozenset(names)


# ── 글과 칸의 검사 ───────────────────────────────────────────────────────

_FRAG = re.compile(r"^\s*\[(?:조각|하위 이슈)\s*#(\d+)", re.M)
_WAIT = re.compile(r"^\s*상태\s*:\s*기다림")
_WAIT_WHY = ("때를 정해 나중에 띄우는 일은 상자에서 못 정한다. 그때 세션이 상자 밖에서 뜰 수 있다 — 지금 이어 가거나 사람에게 "
             "예약을 부탁한다")


def _others(nums, issues):
    left = sorted(set(nums) - set(issues))
    return " · ".join(f"#{n}" for n in left[:5])


def _targets_why(text, issues):
    """넘긴 이슈로 읽히는 번호 — 콘솔이 `[인계]` 줄에서 이것을 읽어 기다리던 이슈의 선행을 옮긴다(`handdep.move`)."""
    import donefacts
    bad = _others(donefacts.log_targets(text), issues)
    return (f"{bad} 로 넘겼다고 읽히는 글이다. 넘긴 이슈로 적으면 그 이슈와 기다리던 이슈가 바뀐다 — 그 번호를 빼고 적는다" if bad
            else "")


def _repo_card(text):
    """발사 저장소를 묻는 카드 흉내인가 — 그 제목의 답이 곧 이슈의 저장소가 되어(`repos.apply_repo_answer`) 다른 저장소의
    클론을 받는 상자를 띄울 수 있다."""
    import repos
    return repos.ASK_TITLE in text


def _log_why(a):
    text = a.q.get("text", "").strip()
    if text.startswith("[인계]"):
        why = _targets_why(text, a.issues)
        if why:
            return why
    bad = _others((int(n) for n in _FRAG.findall(text)), a.issues)
    if bad:
        return f"하위 이슈 {bad} 의 일로 적는 줄이다. 그 이슈는 이 세션의 것이 아니다"
    if text.startswith("[결정 필요]") and _repo_card(text):
        return "세션을 띄울 저장소는 관제소가 묻는다"
    return ""


def _decided_why(a):
    return "세션을 띄울 저장소는 사람이 정한다" if _repo_card(a.q.get("title", "")) else ""


_THOUGHTS = "녹음은 상자에서 지우지 못하고 지우자는 승인도 청하지 못한다 — 사람이 「아이디어」 화면에서 지운다"


def _approve_why(a):
    if a.q.get("kind") == "thoughts":
        return _THOUGHTS
    if a.q.get("kind") == "launch":
        return "띄우기 승인은 상자에서 청하지 못한다. 상자는 다른 이슈를 띄우지 않는다 — 설계 승인(design)만 올린다"
    if a.q.get("kind") != "design":
        return "머지 승인은 상자에서 청하지 못한다. 머지 등록은 사람이 상자 밖에서 한다 — 설계 승인(design)만 올린다"
    return "저장소와 브랜치는 머지 승인의 칸이다" if a.q.get("repo") or a.q.get("branch") else ""


def _close_why(a):
    to = a.q.get("to", "").strip().lstrip("#")
    if to and to != "사람" and not (to.isdecimal() and int(to) in a.issues):
        return "받은 이슈(--to)로 이 세션의 이슈가 아닌 번호를 못 적는다. 사람 몫이면 --to 사람 이다"
    return _targets_why(a.q.get("note", "").strip(), a.issues)


def _wait_text_why(text):
    return _WAIT_WHY if any(_WAIT.match(ln) for ln in text.splitlines()) else ""


def _handoff_why(a):
    if a.q.get("launch", "") not in ("", "0"):
        return "launch 는 0(띄우지 않음)만 받는다"
    return _wait_text_why(a.text)


def _pan_why(a):
    v = a.text.strip()
    if not re.fullmatch(r"[0-9]{1,4}", a.q.get("k", "")):
        return "판 번호(k)가 숫자가 아니다"
    if v.startswith("기다림"):
        return _WAIT_WHY
    m = re.match(r"안\s*함\s+([0-9]{1,12})\.", v)
    return "다른 이슈의 결정을 근거로 못 적는다" if m and int(m.group(1)) not in a.issues else ""


def _dispose_why(a):
    kind = a.q.get("kind", "").strip()
    if kind not in ("이어서", "등록만", "기록만"):
        return "처분은 「이어서」·「등록만」·「기록만」이다"
    if a.q.get("dep", "") not in ("", "0") and kind != "등록만":
        return "선행은 새 이슈에만 단다"
    cov = a.q.get("covered", "").strip()
    if cov and not (cov.isdecimal() and int(cov) in a.issues):
        return "다른 이슈가 맡았다고 못 적는다"
    addr = a.q.get("for", "").strip()
    return "" if not addr or re.fullmatch(rf"{a.n}\.[0-9]{{1,9}}", addr) else "이 이슈의 결정이 아니다"


# 새 이슈의 칸 가운데 상자가 못 쓰는 것과 대신 할 일(이슈 #20643). 상자는 등록만 하고 띄우는 것은 사람이다
_BY_PERSON = "담당, 선행, 모델은 사람이 정한다 — 원하는 것은 본문에 적는다"
_NEW_NO = {
    "now": "상자에서는 새 이슈를 띄우지 못한다 — --now 를 빼고 등록만 한다",
    "parent": "조정 하위 이슈는 상자에서 만들지 못한다 — --parent 를 빼고 본문에 관계를 적는다",
    "project": "프로젝트는 사람이 묶는다 — --project 를 빼고 본문에 적는다",
    "to_claude": _BY_PERSON, "owner": _BY_PERSON, "dep": _BY_PERSON, "model": _BY_PERSON, "effort": _BY_PERSON,
    "refine": "재해석 세션은 상자에서 띄우지 못한다 — 등록만 한다",
}


def _new_why(a):
    if not a.q.get("title", "").strip():
        return "제목이 비었다"
    req = a.q.get("req", "").strip().lstrip("#")
    if req in ("", "none", "new") or (req.isdecimal() and int(req) in a.issues):
        return ""
    return "이 세션의 이슈가 아닌 요건에는 못 단다 — --req 를 빼거나 none 을 준다"


def _req_why(a):
    op = a.q.get("op", "")
    if op not in ("attach", "detach", "set"):
        return "요건으로 지정하거나 내리면 다른 이슈까지 바뀐다 — 사람이 화면에서 한다"
    if op == "attach":
        to = a.q.get("req", "").strip().lstrip("#")
        if not (to.isdecimal() and int(to) in a.issues):
            return "이 세션의 이슈가 아닌 요건에는 못 단다"
    return "" if a.q.get("back", "") in ("", "detail") else "back 은 detail 만 받는다"


def _wait_decision_why(a):
    if a.q.get("on") not in ("0", "1"):
        return "on 은 1 또는 0 이다"
    if a.q.get("by") != "session":
        return "세션이 다는 표식은 by=session 이다"
    return "" if a.q.get("back", "") in ("", "detail") else "back 은 detail 만 받는다"


def _answer_why(a):
    # 빈 via 는 콘솔이 「사람이 화면에서 답했다」로 적고, 그 답은 세션을 띄운다(`batch.resume_on_decision`)
    if a.q.get("via") not in ("session", "session-default"):
        return "사람의 답으로 적을 수 없다. 사용자가 대화로 답했으면 --via-session, 기본값으로 가면 --session-default 를 쓴다"
    return ""


# ── 표 ───────────────────────────────────────────────────────────────────
# 열쇠는 「메서드 주소꼴」이다. `<n>` 은 이 세션의 이슈, `<d>` 는 그 이슈의 결정, `<s>` 는 이 세션의 id8 이어야 한다.
# 값이 글이면 거절하는 끝점과 그 까닭이다 — `bin/issue-*` 가 부르는 주소는 어느 쪽이든 여기 있어야 한다(tests/test_ar_routes.py).

_LOG = Rule(form=_f("text", "not_same"), check=_log_why)
_MERGE = "머지는 상자에서 등록하지 못한다. 게이트가 이 브랜치의 코드를 상자 밖에서 돌린다 — 사람이 상자 밖에서 올린다"
_SECRET = "비밀값은 상자에서 청하거나 꺼내지 못한다 — 이 판은 API 구동기 세션에 값을 넘기지 않는다"
_PRESS = "확인자를 띄우고 안 띄우는 것은 사람이 관제소 화면에서만 정한다. 청하는 것은 `watchdog proof prompt`, 결과는 `watchdog proof wait` 다"
_QUEUE = "머지 큐에는 다른 이슈의 일이 함께 있다 — 상자에서 보지 못한다"

TABLE = {
    "GET /api/issues/<n>": Rule(),
    "GET /api/decisions": Rule(query=_f("issue", "pending")),
    "GET /api/session/<s>/issues": Rule(),
    "POST /api/issues/<n>/keep-session": Rule(query=_f("bg"), me="bg", fill_me=True),
    # 이어달리기 — 옛 세션의 id 는 중계가 채우고, 모델과 권한은 콘솔이 옛 세션의 것을 쓴다
    "POST /api/issues/<n>/relay": Rule(query=_f("old_id8"), form=_f("branch", "head", "prompt", "handoff"), me="old_id8",
                                       fill_me=True, launch=True, timeout=120,
                                       no={"name": "다음 세션의 이름은 관제소가 이슈 제목으로 짓는다 — --name 을 빼라"}),
    "POST /issues/<n>/log": _LOG._replace(done302=True),
    "POST /issues/<n>/log/check": _LOG,
    "POST /issues/<n>/settle": Rule(form=_f("text", "kind", "not_same"), check=_log_why),
    # 넘김이 짚는 다른 이슈 번호(`to`)는 적기만 한다 — 그 이슈는 안 바뀌고, 사람이 바로 알림을 받아 뒤집을 수 있다
    "POST /issues/<n>/said": Rule(form=_f("mid", "act", "line", "what", "now", "why", "to", "for", "not_moved")),
    "POST /issues/<n>/approve-ask": Rule(form=_f("kind", "repo", "branch", "issues", "text", "check", "not_same"), check=_approve_why,
                                         no={"ids": _THOUGHTS}),
    "POST /issues/<n>/attach": Rule(query=_f("bg", "origin"), me="bg", fill_me=True),
    "POST /issues/<n>/close": Rule(query=_f("note", "no_report", "drop_decisions", "end", "stop", "to"), me="stop", launch=True,
                                   check=_close_why, timeout=120),
    "POST /issues/<n>/commits": Rule(query=_f("branch", "source", "gh"), raw=(TEXT,),
                                     check=lambda a: "" if a.q.get("source", "cli") == "cli" else "source 는 cli 만 받는다"),
    "POST /issues/<n>/decided": Rule(form=_f("title", "chose", "why", "step", "over"), many=_f("over"), check=_decided_why),
    "POST /issues/<n>/dispose": Rule(form=_f("kind", "title", "why", "size", "body", "dep", "covered", "for"), check=_dispose_why,
                                     no={"repo": "새 이슈의 저장소는 이 이슈의 것을 잇는다 — --repo 를 빼라"}),
    "POST /issues/<n>/handoff": Rule(query=_f("title", "outside", "replace", "launch", "size", "bg"), raw=(TEXT,), me="bg",
                                     fill_me=True, launch=True, check=_handoff_why, timeout=120),
    "POST /issues/<n>/ledger": Rule(raw=(TEXT,)),
    "POST /issues/<n>/milestone": Rule(raw=(TEXT,), check=lambda a: _wait_text_why(a.text)),
    "POST /issues/<n>/owner-hint": Rule(query=_f("why")),
    "POST /issues/<n>/pan": Rule(query=_f("k"), raw=(TEXT,), check=_pan_why),
    "POST /issues/<n>/promote-ask": "팀으로 올리기는 상자 안의 글을 팀 서버로 내보내 상자에서 하지 못한다 — 사람이 이슈 화면에서 올린다",
    "POST /issues/<n>/proof-ask": Rule(raw=(JSON,), max_body=PROOF_MAX),
    "GET /issues/<n>/proof-ask": Rule(proof=True, timeout=120),
    "GET /proof-ask/<d>": _PRESS,
    "POST /proof-ask/<d>": _PRESS,
    "POST /issues/<n>/report": Rule(query=_f("title", "commit", "no_change"), raw=(HTML, TAR), timeout=120,
                                    max_body=48 * 1024 * 1024),
    "POST /issues/<n>/req": Rule(form=_f("op", "req", "requester", "recipient", "set", "back"), many=_f("set"), check=_req_why),
    "POST /issues/<n>/scope": Rule(query=_f("not_same"), raw=(TEXT,), check=lambda a: _wait_text_why(a.text)),
    "POST /issues/<n>/session": Rule(form=_f("notify", "skip_perms", "pf_force", "decision", "reading"), launch=True, timeout=120),
    "POST /issues/<n>/wait-decision": Rule(form=_f("on", "by", "back"), check=_wait_decision_why),
    "POST /decisions/<d>/answer": Rule(form=_f("opt", "text", "via", "sq"), check=_answer_why),
    "POST /decisions/<d>/reopen": Rule(form=_f()),

    "POST /issues/<n>/secret-ask": _SECRET,
    "POST /api/secret/take": _SECRET,
    "GET /secret/<d>": _SECRET,
    "POST /thoughts/drop": _THOUGHTS,
    "POST /secret/<d>": _SECRET,
    # 등록만 한다 — 콘솔이 「사람이 띄울 판」과 구동기 표식을 달고 위임 처분의 하루 상한으로 센다(`disposition.box_*`)
    "POST /issues/new": Rule(form=_f("title", "body", "size", "tags", "req", "requester", "recipient"), no=_NEW_NO, check=_new_why,
                             new=True, added=True),
    "POST /issues/<n>/spawn": "새 이슈의 세션은 상자에서 띄우지 못한다 — 사람이 띄운다",
    "POST /issues/<n>/split": "이슈 나누기는 새 이슈를 만들어 상자에서 하지 못한다",
    "POST /issues/<n>/promote": "팀으로 올리기 확인은 사람이 한다",
    "POST /issues/<n>/file": "첨부 올리기는 상자에서 쓰는 명령이 없어 열지 않았다",
    "POST /issues/<n>/merge-request": _MERGE,
    "POST /issues/merge": "이슈 합치기는 다른 이슈를 닫아 상자에서 하지 못한다",
    "GET /api/issues": "이슈 목록에는 다른 이슈가 있다 — 상자에서는 이 세션의 이슈만 번호로 읽는다",
    "POST /api/issues/<n>": "담당, 선행, 발사 옵션은 사람이 정한다",
    "POST /api/guard/relay": "인계 허가는 새 세션을 스스로 띄우는 쪽이 묻는다. 상자에서는 `handoff-relay` 를 옵션 없이 부르면 관제소가 띄운다",
    "GET /api/issues/<n>/relay-facts": "다음 세션의 이름은 관제소가 짓는다",
    "GET /api/merge": _QUEUE,
    "GET /api/merge/<m>": _QUEUE,
    "GET /merge/<m>/log": _QUEUE,
    "POST /api/merge/<m>/bump": _QUEUE,
    "POST /decisions/<d>/defer": "결정을 밀어 두는 것은 사람이 한다",
    "POST /decisions/<d>/flip": "정한 것을 뒤집는 것은 사람이 한다",
}
# 중계가 `X-Watchdog-Src` 에 그대로 옮기는 명령 이름. 그 밖은 `SRC_BOX` 로 적는다
CLI_NAMES = frozenset({"issue", "issue-answer", "issue-ask", "issue-attach", "issue-close", "issue-commit", "issue-decided",
                       "issue-decisions", "issue-dispose", "issue-followup", "issue-launch", "issue-ledger", "issue-log",
                       "issue-merge", "issue-milestone", "issue-new", "issue-owner-hint", "issue-pan", "issue-promote-ask",
                       "issue-report", "issue-req", "issue-said", "issue-scope", "issue-secret", "issue-split", "issue-wait-decision",
                       "merge-bump", "merge-request", "merge-status", "relay-guard"})
SRC_BOX = "apirun-box"

_PART = {"<n>": r"(?P<n>[1-9][0-9]{0,8})", "<d>": r"(?P<d>[1-9][0-9]{0,11})", "<m>": r"[1-9][0-9]{0,11}",
         "<s>": r"(?P<s>[0-9a-f]{8})"}


def _compile(key):
    method, path = key.split(" ", 1)
    return method, re.compile("".join(_PART.get(p, re.escape(p)) for p in re.split(r"(<[ndms]>)", path)))


_ROUTES = tuple((*_compile(k), k) for k in TABLE)


def _find(method, path):
    """(표의 열쇠, 맞은 자리) 또는 (None, 그 주소가 받는 메서드들)."""
    seen = []
    for m, pat, key in _ROUTES:
        hit = pat.fullmatch(path)
        if hit and m == method:
            return key, hit
        if hit:
            seen.append(m)
    return None, seen


# ── 읽기 ─────────────────────────────────────────────────────────────────

class _Bad(Exception):
    pass


def _pairs(raw, where):
    """`a=1&b=2` → [(칸, 값)]. 한 번만 풀고, UTF-8 이 아니거나 제어 문자가 든 것은 거절한다."""
    if not raw:
        return []
    if not raw.isascii():
        raise _Bad(f"{where}에 ASCII 가 아닌 글자가 있다")
    if re.search(r"%(?![0-9A-Fa-f]{2})", raw):
        raise _Bad(f"{where}의 % 표기가 깨졌다")
    try:
        out = urllib.parse.parse_qsl(raw, keep_blank_values=True, strict_parsing=True, errors="strict", max_num_fields=64)
    except (ValueError, UnicodeDecodeError) as e:
        raise _Bad(f"{where}을 못 읽었다") from e
    if any("\0" in k + v for k, v in out):
        raise _Bad(f"{where}에 NUL 이 있다")
    return out


def _fields(pairs, allow, many, where, no=None):
    out = {}
    for k, v in pairs:
        if k not in allow:
            raise _Bad((no or {}).get(k) or f"상자에서 쓸 수 없는 칸이다: {k[:40]!r}({where})")
        if k in out and k not in many:
            raise _Bad(f"같은 칸이 두 번 왔다: {k}({where})")
        out.setdefault(k, v)
    return out


def _header(headers, name):
    got = [v for k, v in (headers.items() if hasattr(headers, "items") else headers) if k.lower() == name]
    if len(got) > 1:
        raise _Bad(f"머리말 {name} 이 두 번 왔다")
    return got[0].strip() if got else ""


def _path(raw_path):
    if not isinstance(raw_path, str) or not raw_path.isascii() or len(raw_path) > MAX_TARGET:
        raise _Bad("주소가 너무 길거나 ASCII 가 아니다")
    if not re.fullmatch(r"/[!-~]*", raw_path) or "#" in raw_path:
        raise _Bad("주소의 꼴이 아니다")
    path, _, query = raw_path.partition("?")
    # 표의 주소에는 풀 글자가 없다 — `%2e`·`%2f` 를 풀어 견주는 대신 % 자체를 받지 않는다
    if "%" in path or "\\" in path or "//" in path or any(p in (".", "..") for p in path.split("/")):
        raise _Bad("주소에 풀거나 접어야 할 글자가 있다")
    return path, query


def target(method, raw_path):
    """본문을 읽기 전의 물음 → 받을 본문의 상한(바이트). 표에 없거나 거절하는 끝점이면 0."""
    try:
        path, _query = _path(raw_path)
    except _Bad:
        return 0
    rule = TABLE.get(_find(method, path)[0])
    return rule.max_body if isinstance(rule, Rule) and (rule.raw or rule.form is not None) else 0


def decide(method, raw_path, headers, body, *, id8, issues, decision_issue, launches_api) -> Verdict:
    """넘길 것인가 — `issues` 는 이 세션에 묶인 이슈 번호, `decision_issue(결정 id)` 는 그 결정의 이슈나 None(없거나 사람만 답하는
    결정), `launches_api()` 는 지금 새 세션이 API 로 뜨나."""
    return plan(method, raw_path, headers, body, id8=id8, issues=issues, decision_issue=decision_issue,
                launches_api=launches_api)[0]


def plan(method, raw_path, headers, body, *, id8, issues, decision_issue, launches_api):
    """(Verdict, Call 또는 None). `Call` 은 넘길 때만 있다."""
    try:
        return Verdict(True, ""), _plan(method, raw_path, headers, body or b"", id8, frozenset(issues), decision_issue,
                                        launches_api)
    except _Bad as e:
        return Verdict(False, str(e)), None


def _plan(method, raw_path, headers, body, id8, issues, decision_issue, launches_api):
    path, query = _path(raw_path)
    key, hit = _find(method, path)
    if key is None:
        raise _Bad(f"이 주소는 {'·'.join(hit)} 만 받는다" if hit else "상자에서 부를 수 없는 주소다")
    rule = TABLE[key]
    if not isinstance(rule, Rule):
        raise _Bad(rule)
    at = hit.groupdict()
    n = int(at.get("n") or 0)
    q = _pairs(query, "질의")
    fields = _fields(q, rule.query, (), "질의", rule.no)
    if at.get("s") and at["s"] != id8:
        raise _Bad("다른 세션의 일은 상자에서 보지 못한다")
    if at.get("d"):
        n = decision_issue(int(at["d"])) or 0
        if n not in issues:
            raise _Bad("이 세션의 이슈에 달린 결정이 아니거나, 사람만 답하는 결정이다")
    if key == "GET /api/decisions":
        want = fields.get("issue", "")
        if not re.fullmatch(r"[1-9][0-9]{0,8}", want):
            raise _Bad("이슈 번호를 준다 — 상자에서는 이 세션의 이슈의 결정만 읽는다")
        n = int(want)
    if not at.get("s") and not rule.new and n not in issues:
        mine = " · ".join(f"#{i}" for i in sorted(issues)) or "없음"
        raise _Bad(f"#{n} 은 이 세션의 이슈가 아니다. 상자에서는 이 세션의 이슈만 읽고 쓴다(지금 {mine})")
    if rule.me:
        got = fields.get(rule.me, "")
        if got and got != id8:
            raise _Bad(f"다른 세션을 가리킨다({rule.me})")
        if not got and rule.fill_me:
            q = [(k, v) for k, v in q if k != rule.me] + [(rule.me, id8)]
            fields[rule.me] = id8
    if len(body) > (rule.max_body if rule.raw or rule.form is not None else 0):
        raise _Bad("본문이 상한을 넘는다" if rule.raw or rule.form is not None else "이 주소는 본문을 받지 않는다")
    sent, _, _params = _header(headers, "content-type").partition(";")
    sent = sent.strip().lower()
    ctype, text, out = "", "", b""
    if rule.form is not None:
        if sent != FORM:
            raise _Bad(f"본문 형식이 {FORM} 이 아니다")
        try:
            pairs = _pairs(body.decode("ascii"), "본문")
        except UnicodeDecodeError:
            raise _Bad("본문에 ASCII 가 아닌 글자가 있다") from None
        form = _fields(pairs, rule.form | {"token"}, rule.many, "본문", rule.no)
        both = set(form) & set(fields)
        if both:
            raise _Bad(f"같은 칸이 질의와 본문에 있다: {sorted(both)[0]}")
        fields = {**fields, **form}
        ctype, out = FORM, urllib.parse.urlencode([(k, v) for k, v in pairs if k != "token"]).encode("ascii")
    elif rule.raw:
        kinds = {c.split(";")[0]: c for c in rule.raw}
        # `urllib` 은 형식을 안 준 본문에 폼 형식을 붙인다 — 글만 받는 끝점에서는 그것도 글이다
        if len(kinds) == 1 and sent in ("", FORM):
            sent = next(iter(kinds))
        if sent not in kinds:
            raise _Bad("이 주소가 받는 본문 형식이 아니다")
        ctype, out = kinds[sent], body
        if TEXT in rule.raw:
            try:
                text = body.decode("utf-8")
            except UnicodeDecodeError:
                raise _Bad("본문이 UTF-8 글이 아니다") from None
            if "\0" in text:
                raise _Bad("본문에 NUL 이 있다")
    if rule.check:
        why = rule.check(Ask(n, fields, text, issues))
        if why:
            raise _Bad(why)
    if rule.launch and not _api(launches_api):
        raise _Bad("지금 새 세션은 상자 밖에서 뜬다. 상자 안의 글이 그 세션의 지시문이 되지 않게 넘기지 않는다 — 결정으로 올려 "
                   "사람에게 맡긴다")
    return Call(method, path + ("?" + urllib.parse.urlencode(q) if q else ""), out, ctype, rule.form is not None, rule.done302,
                rule.timeout, rule.added, n if rule.proof else 0)


def _api(launches_api):
    try:
        return launches_api() is True
    except Exception:  # noqa: BLE001 — 어디로 뜰지 모르면 넘기지 않는다
        return False
