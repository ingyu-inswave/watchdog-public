"""상자 → 콘솔 끝점 표(이슈 #20637 작업 4) — 표의 줄마다 넘기는 꼴과 거절하는 꼴, 빠져나가려는 주소, 새 명령의 분류 그물."""
import ast
import glob
import os
import re
import sys
import urllib.parse

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_WD = os.path.dirname(os.path.dirname(_PLUGIN))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, _WD)                 # 핵심

import ar_routes as R  # noqa: E402
import repos  # noqa: E402

ME, OTHER, SELF8 = 40001, 40002, "0a1b2c3d"
FORM = {"Content-Type": R.FORM}


def plan(method, path, body=b"", headers=None, *, issues=(ME,), api=True, dec={7: ME, 8: OTHER}):
    if isinstance(body, (dict, list)):
        body, headers = urllib.parse.urlencode(body, doseq=True).encode(), {**FORM, **(headers or {})}
    return R.plan(method, path, headers or {}, body, id8=SELF8, issues=frozenset(issues), decision_issue=dec.get,
                  launches_api=lambda: api)


def ok(*a, **kw):
    v, call = plan(*a, **kw)
    assert v.ok, v.why
    return call


def no(*a, **kw):
    v, call = plan(*a, **kw)
    assert not v.ok and v.why and call is None
    return v.why


# 표의 열쇠 → 넘어가는 보기 하나(주소, 본문)
GOOD = {
    "GET /api/issues/<n>": (f"/api/issues/{ME}", b""),
    "GET /api/decisions": (f"/api/decisions?issue={ME}&pending=1", b""),
    "GET /api/session/<s>/issues": (f"/api/session/{SELF8}/issues", b""),
    "POST /api/issues/<n>/relay": (f"/api/issues/{ME}/relay", {"branch": "feat", "head": "a" * 40, "prompt": "이어서",
                                                               "handoff": "# HANDOFF — 이을 일"}),
    "POST /api/issues/<n>/keep-session": (f"/api/issues/{ME}/keep-session?bg={SELF8}", b""),
    "POST /issues/<n>/log": (f"/issues/{ME}/log", {"token": "box", "text": "쟀다"}),
    "POST /issues/new": ("/issues/new", {"token": "box", "title": "새 일", "body": "글", "size": "S", "tags": "ui", "req": "none",
                                         "requester": "가", "recipient": "나"}),
    "POST /issues/<n>/log/check": (f"/issues/{ME}/log/check", {"token": "box", "text": "[결정 필요] 무엇"}),
    "POST /issues/<n>/settle": (f"/issues/{ME}/settle", {"token": "box", "kind": "fork", "text": "[결정 필요] 무엇"}),
    "POST /issues/<n>/said": (f"/issues/{ME}/said", {"token": "box", "mid": "c0000abcd", "act": "넘김", "what": "게이트", "to": str(OTHER),
                                                     "why": "그쪽 일이다"}),
    "POST /issues/<n>/approve-ask": (f"/issues/{ME}/approve-ask", {"token": "box", "kind": "design", "repo": "", "branch": "",
                                                                  "text": "글"}),
    "POST /issues/<n>/attach": (f"/issues/{ME}/attach?bg={SELF8}&origin=attach", b""),
    "POST /issues/<n>/close": (f"/issues/{ME}/close?" + urllib.parse.urlencode({"note": "끝냈다", "end": "완료", "stop": SELF8}), b""),
    "POST /issues/<n>/commits": (f"/issues/{ME}/commits?branch=x&source=cli&gh=", "abc\x1f제목".encode()),
    "POST /issues/<n>/decided": (f"/issues/{ME}/decided", [("token", "box"), ("title", "가"), ("chose", "나"), ("over", "다"),
                                                           ("over", "라")]),
    "POST /issues/<n>/dispose": (f"/issues/{ME}/dispose", {"kind": "기록만", "title": "가", "why": "나", "size": "", "body": "",
                                                           "dep": "", "covered": "", "for": f"{ME}.3"}),
    "POST /issues/<n>/handoff": (f"/issues/{ME}/handoff?title=t&bg={SELF8}&outside=o", "남은 일".encode()),
    "POST /issues/<n>/ledger": (f"/issues/{ME}/ledger", b"| a |"),
    "POST /issues/<n>/milestone": (f"/issues/{ME}/milestone", "### 판 1/1\n상태: 진행".encode()),
    "POST /issues/<n>/owner-hint": (f"/issues/{ME}/owner-hint?why=w", b""),
    "POST /issues/<n>/pan": (f"/issues/{ME}/pan?k=1", "끝남 abcdef1".encode()),
    "POST /issues/<n>/proof-ask": (f"/issues/{ME}/proof-ask", b"{}"),
    "GET /issues/<n>/proof-ask": (f"/issues/{ME}/proof-ask", b""),
    "POST /issues/<n>/report": (f"/issues/{ME}/report?title=t", b"<html></html>"),
    "POST /issues/<n>/req": (f"/issues/{ME}/req", {"token": "box", "back": "detail", "op": "detach"}),
    "POST /issues/<n>/scope": (f"/issues/{ME}/scope", "- 밖: 나머지".encode()),
    "POST /issues/<n>/session": (f"/issues/{ME}/session", {"token": "box", "notify": "1", "skip_perms": "1"}),
    "POST /issues/<n>/wait-decision": (f"/issues/{ME}/wait-decision", {"token": "box", "on": "1", "by": "session", "back": "detail"}),
    "POST /decisions/<d>/answer": ("/decisions/7/answer", {"token": "box", "opt": "1", "text": "그래", "via": "session"}),
    "POST /decisions/<d>/reopen": ("/decisions/7/reopen", {"token": "box"}),
}
HDR = {"POST /issues/<n>/report": {"Content-Type": "text/html; charset=utf-8"},
       "POST /issues/<n>/proof-ask": {"Content-Type": "application/json"}}
RULES = [k for k, v in R.TABLE.items() if isinstance(v, R.Rule)]
REFUSED = [k for k, v in R.TABLE.items() if isinstance(v, str)]


def _fill(key, n=ME):
    method, path = key.split(" ", 1)
    return method, path.replace("<n>", str(n)).replace("<d>", "7").replace("<m>", "5").replace("<s>", SELF8)


def test_every_allowed_row_has_an_example():
    assert set(GOOD) == set(RULES)


@pytest.mark.parametrize("key", RULES)
def test_row_passes_for_own_issue(key):
    path, body = GOOD[key]
    call = ok(key.split(" ")[0], path, body, HDR.get(key))
    assert call.path.partition("?")[0] == path.partition("?")[0]
    assert b"token" not in call.body


@pytest.mark.parametrize("key", [k for k in RULES if "<s>" not in k and not R.TABLE[k].new])
def test_row_refuses_other_issue(key):
    path, body = GOOD[key]
    path = path.replace(str(ME), str(OTHER)).replace("/decisions/7/", "/decisions/8/")
    assert "이 세션의 이슈" in no(key.split(" ")[0], path, body, HDR.get(key))


@pytest.mark.parametrize("key", REFUSED)
def test_refused_row_says_why(key):
    method, path = _fill(key)
    assert no(method, path) == R.TABLE[key]


@pytest.mark.parametrize("key", [k for k in RULES if not R.TABLE[k].new])
def test_unknown_query_field_is_refused(key):
    path, body = GOOD[key]
    assert "쓸 수 없는 칸" in no(key.split(" ")[0], path + ("&" if "?" in path else "?") + "parent=40002", body, HDR.get(key))


@pytest.mark.parametrize("key", [k for k in RULES if R.TABLE[k].form is not None])
def test_unknown_and_doubled_form_fields_are_refused(key):
    path, body = GOOD[key]
    pairs = list(body.items()) if isinstance(body, dict) else body
    method = key.split(" ")[0]
    assert "쓸 수 없는 칸" in no(method, path, pairs + [("stop_first", "x")])
    assert "두 번" in no(method, path, [*pairs, ("token", "box"), ("token", "box")])
    assert "본문 형식" in no(method, path, urllib.parse.urlencode(pairs).encode(), {"Content-Type": "multipart/form-data; boundary=x"})


def test_doubled_query_and_decisions_without_issue():
    assert "두 번" in no("GET", f"/api/decisions?issue={ME}&issue={OTHER}")
    assert "두 번" in no("GET", f"/api/decisions?issue={ME}&%69ssue={OTHER}")
    for q in ("", "?pending=1", "?issue=", "?issue=%2B40001", f"?issue=0{ME}", "?issue=٤"):
        no("GET", "/api/decisions" + q)


@pytest.mark.parametrize("path", [
    f"/issues/{ME}/../{OTHER}/log", f"/issues/{ME}/%2e%2e/{OTHER}/log", f"/issues/{ME}/%2E./log", f"/issues/{ME}%2flog",
    f"/issues/%34{str(ME)[1:]}/log", f"//issues/{ME}/log", f"/issues//{ME}/log", f"/issues/{ME}/log/", f"/issues/{ME}/log//check",
    f"/issues/0{ME}/log", f"/issues/{ME}/log;x=1", f"/issues/{ME}\\log", f"/issues/{ME}/log#a", f"http://h/issues/{ME}/log",
    f"/issues/{ME}/LOG", f"/issues/{ME}/log\t", f"/issues/{ME}/log/3/delete", f"/issues/{ME}/state", f"/issues/{ME}/session/kill",
    "/", "/op", "/issues", "/v1/chat/completions", "/issues/４0001/log", f"/issues/-{ME}/log", "/api/issues/" + "9" * 30,
])
def test_escaping_paths_are_refused(path):
    no("POST", path, {"token": "box", "text": "가"})


def test_wrong_method_and_long_target():
    assert "POST" in no("GET", f"/issues/{ME}/log")
    no("PUT", f"/issues/{ME}/log")
    no("GET", f"/api/decisions?issue={ME}&pending=" + "a" * R.MAX_TARGET)


@pytest.mark.parametrize("raw", [b"text=%zz", b"text=%ff", b"text=a%00b", "text=가".encode(), b"text", b"a=1&&text=b", b"&".join([b"a=1"] * 70)])
def test_broken_form_is_refused(raw):
    no("POST", f"/issues/{ME}/log", raw, FORM)


def test_values_are_decoded_once_and_rewritten():
    call = ok("POST", f"/issues/{ME}/log", b"token=box&text=%2541%26text%3Db", FORM)
    assert urllib.parse.parse_qsl(call.body.decode()) == [("text", "%41&text=b")]
    assert call.form and call.done302


def test_body_where_none_belongs_and_too_large():
    assert "본문" in no("GET", f"/api/issues/{ME}", b"x")
    assert "본문" in no("POST", f"/issues/{ME}/owner-hint", b"x")
    assert "상한" in no("POST", f"/issues/{ME}/scope", b"x" * (R.TEXT_MAX + 1))
    assert R.target("POST", f"/issues/{ME}/owner-hint") == 0 == R.target("POST", f"/issues/{ME}/spawn") == R.target("POST", "/x")
    assert R.target("POST", "/issues/new") == R.TEXT_MAX
    assert R.target("POST", f"/issues/{ME}/scope") == R.TEXT_MAX


def test_not_same_crosses_the_box():
    """합격선의 「밖」 검사를 지나는 번호(이슈 #20836) — 상자 세션도 같은 길로 지난다."""
    for tail in ("log", "log/check", "settle", "approve-ask"):
        fields = {"token": "box", "text": "[결정 필요] 무엇", "not_same": "2684,2690"}
        if tail == "settle":
            fields["kind"] = "fork"
        if tail == "approve-ask":
            fields["kind"] = "design"
        assert b"not_same=2684" in ok("POST", f"/issues/{ME}/{tail}", fields).body
    assert ok("POST", f"/issues/{ME}/scope?not_same=2684,2690", b"a")


def test_raw_body_kinds():
    assert ok("POST", f"/issues/{ME}/scope", b"a", FORM).ctype == R.TEXT      # urllib 이 붙이는 폼 형식
    no("POST", f"/issues/{ME}/scope", b"\xff")
    no("POST", f"/issues/{ME}/scope", b"a\0")
    no("POST", f"/issues/{ME}/report", b"x")
    assert ok("POST", f"/issues/{ME}/report", b"\0\xff", {"content-type": "application/x-tar"}).body == b"\0\xff"


def test_session_identity_fields():
    for path in (f"/api/issues/{ME}/keep-session", f"/issues/{ME}/attach", f"/issues/{ME}/handoff?title=t", f"/issues/{ME}/close"):
        name = "stop" if path.endswith("close") else "bg"
        assert "다른 세션" in no("POST", path + ("&" if "?" in path else "?") + f"{name}=ffffffff")
    assert ok("POST", f"/issues/{ME}/handoff?title=t&bg=").path.endswith(f"bg={SELF8}")       # 빈 칸은 채운다
    assert ok("POST", f"/api/issues/{ME}/keep-session").path.endswith(f"?bg={SELF8}")
    assert "stop" not in ok("POST", f"/issues/{ME}/close?note=a").path                         # 살려 두려는 닫기
    assert "다른 세션" in no("GET", "/api/session/ffffffff/issues")
    no("POST", f"/issues/{ME}/attach?detach=1")


@pytest.mark.parametrize("key", ["POST /issues/<n>/close", "POST /issues/<n>/handoff", "POST /issues/<n>/session", "POST /api/issues/<n>/relay"])
def test_launching_rows_need_api(key):
    path, body = GOOD[key]
    assert "상자 밖" in no("POST", path, body, api=False)

    def boom():
        raise RuntimeError("설정을 못 읽었다")
    v = R.decide("POST", path, FORM, urllib.parse.urlencode(body).encode() if isinstance(body, dict) else body, id8=SELF8,
                 issues={ME}, decision_issue=lambda d: None, launches_api=boom)
    assert not v.ok


def test_only_launching_rows_ask_the_driver():
    assert {k for k in RULES if R.TABLE[k].launch} == {"POST /issues/<n>/close", "POST /issues/<n>/handoff", "POST /issues/<n>/session",
                                                       "POST /api/issues/<n>/relay"}


def test_relay_names_only_this_session_and_chooses_nothing_else():
    path, body = GOOD["POST /api/issues/<n>/relay"]
    call = ok("POST", path, body)
    assert call.path == f"{path}?old_id8={SELF8}" and call.timeout == 120      # 상자가 안 말해도 중계가 채운다
    assert "다른 세션" in no("POST", f"{path}?old_id8=ffffffff", body)
    for k in ("old_id8", "new_id8", "old_sid", "stop", "delay", "model", "effort", "cwd", "skip_perms", "perm_mode"):
        assert "쓸 수 없는 칸" in no("POST", path, {**body, k: "1"})


def test_session_launch_takes_no_prompt_or_choice():
    for k in ("prompt", "stop_first", "model", "effort", "mode", "perm_mode", "repo", "fmt", "quick"):
        no("POST", f"/issues/{ME}/session", {"token": "box", k: "1"})


def test_close_names_no_other_issue():
    def q(**kw):
        return f"/issues/{ME}/close?" + urllib.parse.urlencode({"end": "인계", **kw})
    assert "받은 이슈" in no("POST", q(to=str(OTHER)))
    assert "받은 이슈" in no("POST", q(to=f"#{OTHER}"))
    ok("POST", q(to="사람"))
    ok("POST", q(to=str(OTHER)), issues=(ME, OTHER))
    # 닫기 글은 `[인계]` 줄이 되고, 콘솔은 거기서 번호를 읽어 기다리던 이슈의 선행을 옮긴다
    assert f"#{OTHER}" in no("POST", q(note=f"남은 일은 #{OTHER} 이 맡는다"))
    assert f"#{OTHER}" in no("POST", q(note=f"끝 (받은 이슈 #{OTHER})"))
    ok("POST", q(note=f"#{OTHER} 의 회귀를 함께 봤다"))


def test_log_marks_that_reach_other_issues():
    def log(text, **kw):
        return plan("POST", f"/issues/{ME}/log", {"token": "box", "text": text}, **kw)[0]
    assert not log(f"[인계] 남은 일은 #{OTHER} 이 맡는다").ok
    assert not log(f"  \n[인계] (받은 이슈 #{OTHER})").ok
    assert log(f"참고: #{OTHER} 이 맡는다").ok                      # 표지가 아니면 읽는 쪽이 없다
    assert not log(f"보고\n[조각 #{OTHER} 발견] 새 일").ok
    assert not log(f"[결정 필요] {repos.ASK_TITLE} — 1) watchdog").ok
    assert log(f"[인계] #{OTHER} 이 맡는다", issues=(ME, OTHER)).ok
    no("POST", f"/issues/{ME}/decided", {"token": "box", "title": repos.ASK_TITLE, "chose": "다른 저장소"})
    for k in ("undo", "lid", "fmt", "back"):
        no("POST", f"/issues/{ME}/log", {"token": "box", "text": "가", k: "1"})


def test_frag_mark_matches_what_the_console_reads():
    import coord
    line = f"[조각 #{OTHER} 발견] 가"
    assert coord.FINDING_RE.match(line) and R._FRAG.search(line)


def test_waiting_launches_are_refused():
    import pan_ledger
    waits = "기다림 2099-01-01 — 조건"
    assert pan_ledger.parse_status(waits)["state"] == "기다림"
    assert "나중에" in no("POST", f"/issues/{ME}/pan?k=1", waits.encode())
    for what in ("scope", "milestone"):
        assert "나중에" in no("POST", f"/issues/{ME}/{what}", f"### 판 1/1\r\n 상태 : {waits}".encode())
    assert "나중에" in no("POST", f"/issues/{ME}/handoff?title=t", f"상태: {waits}".encode())
    for k in ("wait_push", "wait_merge", "wait_until", "wait_room", "cond", "pan", "model", "effort"):
        no("POST", f"/issues/{ME}/handoff?title=t&{k}=1")
    no("POST", f"/issues/{ME}/handoff?title=t&launch=1")
    ok("POST", f"/issues/{ME}/handoff?title=t&launch=0")


def test_pan_cites_only_own_decisions():
    ok("POST", f"/issues/{ME}/pan?k=1", f"안 함 {ME}.2".encode())
    no("POST", f"/issues/{ME}/pan?k=1", f"안 함 {OTHER}.2".encode())
    no("POST", f"/issues/{ME}/pan?k=x", "진행".encode())


def test_merge_approval_and_disposal_fields_are_refused():
    base = {"token": "box", "text": "글"}
    assert "머지" in no("POST", f"/issues/{ME}/approve-ask", {**base, "kind": "merge", "repo": "watchdog", "branch": "x"})
    assert "띄우기" in no("POST", f"/issues/{ME}/approve-ask", {**base, "kind": "launch", "repo": "", "branch": "", "issues": "7"})
    no("POST", f"/issues/{ME}/approve-ask", {**base, "kind": "design", "branch": "x"})
    for more in ({}, {"ids": "a" * 32}):                 # 녹음을 지우자는 승인(이슈 #20838)
        assert "녹음은 상자에서" in no("POST", f"/issues/{ME}/approve-ask", {**base, "kind": "thoughts", "repo": "", "branch": "", **more})
    assert "녹음은 상자에서" in no("POST", "/thoughts/drop", {"token": "box", "decision": f"{ME}.1"})
    d = {"kind": "기록만", "title": "가", "why": "나"}
    ok("POST", f"/issues/{ME}/dispose", {**d, "kind": "등록만", "size": "S", "body": "글", "dep": "1"})
    no("POST", f"/issues/{ME}/dispose", {**d, "kind": "띄우기"})
    no("POST", f"/issues/{ME}/dispose", {**d, "covered": str(OTHER)})
    no("POST", f"/issues/{ME}/dispose", {**d, "for": f"{OTHER}.1"})
    assert "--repo" in no("POST", f"/issues/{ME}/dispose", {**d, "repo": "watchdog"})
    no("POST", f"/issues/{ME}/dispose", {**d, "dep": "1"})


def test_the_box_does_not_name_its_heir():
    """이름의 머리로 배치 세션을 가른다. 상자가 `batch-…` 로 지으면 배치 세션인 척한다."""
    path, form = GOOD["POST /api/issues/<n>/relay"]
    for name in ("batch-edge-push", ""):
        assert "관제소가 이슈 제목으로 짓는다" in no("POST", path, {**form, "name": name})


NEW = {"token": "box", "title": "새 일", "size": "S"}


def test_new_issue_is_marked_to_hand_back_only_the_number():
    call = ok("POST", "/issues/new", NEW)
    assert call.added and not call.done302 and call.form and b"token" not in call.body
    assert ok("POST", "/issues/new", NEW, issues=()).added          # 묶인 이슈가 없으면 콘솔이 거절한다


@pytest.mark.parametrize("field, word", [("now", "띄우지 못한다"), ("parent", "하위 이슈"), ("project", "프로젝트"),
                                         ("owner", "사람이 정한다"), ("to_claude", "사람이 정한다"), ("dep", "사람이 정한다"),
                                         ("model", "사람이 정한다"), ("effort", "사람이 정한다"), ("refine", "재해석")])
def test_new_issue_refuses_each_field_and_says_what_to_do(field, word):
    assert word in no("POST", "/issues/new", {**NEW, field: "1"})


def test_new_issue_other_fields_and_query_are_refused():
    assert "쓸 수 없는 칸" in no("POST", "/issues/new", {**NEW, "back": "/x"})
    assert "프로젝트" in no("POST", "/issues/new", [*NEW.items(), ("project", "a"), ("project", "b")])
    assert "띄우지 못한다" in no("POST", "/issues/new?now=1", NEW)
    assert "제목" in no("POST", "/issues/new", {**NEW, "title": " "})


@pytest.mark.parametrize("req", ["", "none", "new", str(ME), f"#{ME}"])
def test_new_issue_requirement_may_not_point_elsewhere(req):
    ok("POST", "/issues/new", {**NEW, "req": req})
    assert "요건" in no("POST", "/issues/new", {**NEW, "req": str(OTHER)})


def test_req_changes_only_this_issue():
    base = {"token": "box", "back": "detail"}
    for op in ("promote", "demote", ""):
        no("POST", f"/issues/{ME}/req", {**base, "op": op})
    no("POST", f"/issues/{ME}/req", {**base, "op": "attach", "req": str(OTHER)})
    ok("POST", f"/issues/{ME}/req", {**base, "op": "attach", "req": str(OTHER)}, issues=(ME, OTHER))
    ok("POST", f"/issues/{ME}/req", {**base, "op": "set", "requester": "가", "set": ["requester", "recipient"]})
    no("POST", f"/issues/{ME}/req", {**base, "op": "promote", "only": str(OTHER)})


def test_answers_are_never_recorded_as_a_person():
    for via in (None, "", "user", "session-decided"):
        body = {"token": "box", "opt": "1"} | ({} if via is None else {"via": via})
        assert "사람의 답" in no("POST", "/decisions/7/answer", body)
    ok("POST", "/decisions/7/answer", {"token": "box", "opt": "1", "via": "session-default"})
    no("POST", "/decisions/9/reopen", {"token": "box"})             # 없는 결정
    no("POST", f"/issues/{ME}/wait-decision", {"token": "box", "on": "1"})


def test_no_issue_bound():
    assert "없음" in no("GET", f"/api/issues/{ME}", issues=())


# ── 새 명령의 분류 그물 ──────────────────────────────────────────────────

_PATHISH = re.compile(r"/(?:issues|api|decisions|merge)(?:[/?<]|$)")


def _text(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "<x>" for v in node.values)
    return None


def _calls(src):
    """명령 소스가 부르는 주소 → {(메서드 또는 "", 주소꼴)}. 화면에 찍는 주소는 `{base}` 로 시작해 걸리지 않는다."""
    tree, out, inner = ast.parse(src), set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            inner.update(id(v) for v in node.values)
    docs = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef))
            and n.body and isinstance(n.body[0], ast.Expr)}
    named = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "cli_request" and len(node.args) > 1:
            kw = {k.arg: k.value for k in node.keywords}
            method = kw["method"].value if isinstance(kw.get("method"), ast.Constant) else ("" if "method" in kw or "data" in kw else "GET")
            named[id(node.args[1])] = method
    for node in ast.walk(tree):
        t = _text(node)
        # 역슬래시가 든 글자는 응답을 읽는 정규식이고, 낱말에 바로 붙은 값(`/api/issues{qs}`)은 질의다
        if t is None or id(node) in inner or id(node) in docs or not _PATHISH.match(t) or re.search(r"[\s\\]", t):
            continue
        out.add((named.get(id(node), ""), re.sub(r"(?<=[a-z])<x>$", "", t.partition("?")[0])))
    return out


def _known(method, path):
    pats = [k for k in R.TABLE if re.fullmatch("".join("<x>" if p.startswith("<") else re.escape(p)
                                                        for p in re.split(r"(<[ndms]>)", k.split(" ", 1)[1])), path)]
    return any(not method or k.startswith(method + " ") for k in pats)


def _commands():
    return sorted(p for pat in ("issue", "issue-*", "merge-*", "relay-guard") for p in glob.glob(os.path.join(_WD, "bin", pat)))


@pytest.mark.parametrize("path", _commands(), ids=os.path.basename)
def test_every_path_a_command_calls_is_classified(path):
    with open(path, encoding="utf-8") as f:
        calls = _calls(f.read())
    assert calls, f"{os.path.basename(path)} 이 부르는 주소를 못 찾았다 — 그물이 읽을 수 있게 주소를 글자로 적는다"
    # `merge-status` 는 `/api/merge` 뒤에 질의를 잇는다 — 앞머리만 적힌 글자도 표의 주소 그대로여야 한다
    left = sorted(c for c in calls if not _known(*c))
    assert not left, f"ar_routes.TABLE 에 갈래를 정하지 않은 주소: {left}"


def test_the_net_catches_a_new_command():
    src = 'from config import cli_request\ncli_request("issue-x", f"/issues/{n}/brand-new", data=b"", method="POST")\n'
    assert _calls(src) == {("POST", "/issues/<x>/brand-new")} and not _known("POST", "/issues/<x>/brand-new")
    assert not _known("GET", "/issues/<x>/log")


def test_command_names_are_known():
    assert {os.path.basename(p) for p in _commands()} == R.CLI_NAMES
