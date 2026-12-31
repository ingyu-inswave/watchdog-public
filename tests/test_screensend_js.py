"""web/screensend.js — 화면 보내기 창(이슈 #20110 작업 3).

DOM 없는 조각(`wdScreenSendPure`)은 node 로, 창은 진짜 크로미움에서 잰다. 쪽은 `ui.page` 가 그린 실제 셸이고 찍기(`web/bake.js`)도 진짜로 돈다 —
흉내 내는 것은 서버 답뿐이다."""
import base64
import json
import os
import re
import shutil
import subprocess

import pytest

import screensend
import ui
from test_decpanel_js import PW, needs_browser

ASSETS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets")
XSS = "<img src=x onerror=window.__x=1>"


# ── DOM 없는 조각 ────────────────────────────────────────────────────────────

def _pure(expr):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — screensend.js 조각 검사를 건너뛴다")
    # 인자 하나는 128KB 를 못 넘는다 — 스크립트는 표준 입력으로 건넨다
    p = subprocess.run([node, "-"], input="var window={};" + ui.FEEL_JS + "\n" + ui.SCREENSEND_JS + "\nvar P=window.wdScreenSendPure;console.log(JSON.stringify(" + expr + "))",
                       capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def _body(**kw):
    return _pure("P.bodyText(" + json.dumps({"kind": "chat", "text": "고칠 것\n둘째 줄 ", "path": "/issues?view=made", "title": "이슈",
                                              "w": 1280, "h": 800, "masked": 1, "pic": "ok", **kw}) + ")")


def test_body_text_matches_the_fixed_shape():
    at = "\n\n화면: /issues?view=made (이슈) · 1280×800\n자리: (화면 전체)"
    assert _body() == "[화면 보내기] 고칠 것\n둘째 줄" + at + "\n그림에서 입력칸 1곳의 값을 가렸다"
    assert _body(masked=0) == "[화면 보내기] 고칠 것\n둘째 줄" + at
    assert _body(pic="dropped") == "[화면 보내기] 고칠 것\n둘째 줄" + at + "\n그림 없음(사람이 뺐다)"
    assert _body(pic="failed", masked=0) == "[화면 보내기] 고칠 것\n둘째 줄" + at + "\n그림 없음(찍지 못했다)"
    assert _body(kind="issue") == "고칠 것\n둘째 줄" + at + "\n그림에서 입력칸 1곳의 값을 가렸다"
    # 담당자에게 가는 글은 새 이슈와 같고, 그림이 있으면 그 이름이 마지막 줄이다
    assert _body(kind="issue", file="screen-1.jpg") == "고칠 것\n둘째 줄" + at + "\n그림에서 입력칸 1곳의 값을 가렸다\n그림: screen-1.jpg"
    assert _body(kind="issue", file="screen-1.jpg", masked=0) == "고칠 것\n둘째 줄" + at + "\n그림: screen-1.jpg"
    # 마지막에 보낸 곳을 찾는 글머리와 한 글자까지 같다
    assert _body().startswith(screensend.HEAD + " ")


def test_body_text_fits_the_server_limit():
    """글 7,000자에 긴 주소와 제목이 붙어도 대화 보내기의 상한(`TEXT_MAX`)을 안 넘는다."""
    import sessionchat
    assert len(_body(text="가" * 7000, path="/code?q=" + "a" * 4000, title="제" * 100)) <= sessionchat.TEXT_MAX


def test_address_is_shown_readable():
    """보이는 글만 푼다 — 보내는 글의 주소는 그대로다. 못 푸는 조각과 보이지 않는 글자는 적힌 그대로 둔다."""
    cases = {"/issues?q=%EB%B9%84%EB%B0%80+%EB%82%B1%EB%A7%90&v=1": "/issues?q=비밀 낱말&v=1",
             "/a+b/%ED%95%9C?q=x%2By#sel=a+b": "/a+b/한?q=x+y#sel=a+b",
             "/i?q=%E0%A4%A&z=%": "/i?q=%E0%A4%A&z=%", "/i?q=%EB%B9%84%FF": "/i?q=%EB%B9%84%FF",
             "/i?q=a%0Ab%E2%80%AEc%00": "/i?q=a%0Ab%E2%80%AEc%00", "/issues": "/issues"}
    assert _pure("[" + ",".join(f"P.readable({json.dumps(k)})" for k in cases) + "]") == list(cases.values())
    assert "화면: /issues?q=%EB%B9%84 (이슈)" in _body(path="/issues?q=%EB%B9%84")


_DEST = "field:2393"
_AGAIN = ["다시 보내기", "send"]
_ERRORS = [
    ("busy", {"dest": _DEST, "status": 503, "body": None}, "보내지 못했다", _AGAIN, None, False),
    ("relay", {"dest": _DEST, "status": 502, "body": {"error": "x", "state": "failed", "mid": "m1"}},
     "#2393 세션이 아직 읽지 못한다", ["대화 열기", "talk"], _AGAIN, True),
    ("lost", {"dest": _DEST, "net": True, "status": 0, "body": None}, "보내졌는지 모른다", ["대화에서 확인", "talk"], _AGAIN, False),
    ("lost", {"dest": "new", "net": True, "status": 0, "body": None}, "보내졌는지 모른다", ["이슈 목록에서 확인", "list"], _AGAIN, False),
    ("launch", {"dest": "new", "status": 200, "body": {"issue": 20112, "launched": False, "uploaded": ["a"], "failed": []}, "pic": True},
     "#20112 를 만들었지만 세션을 못 띄웠다", ["세션 다시 띄우기", "send"], ["이슈 열기", "issue"], True),
    ("upload", {"dest": "new", "status": 200, "body": {"issue": 20112, "launched": False, "failed": [{"name": "a", "why": "b"}]}},
     "#20112 를 만들었지만 그림을 못 올렸다", ["그림 올리고 띄우기", "send"], ["이슈 열기", "issue"], True),
    ("upload", {"dest": "new", "status": 200, "bare": True, "body": {"issue": 20112, "launched": False, "failed": [{"name": "a", "why": "b"}]}},
     "#20112 를 만들었지만 그림을 못 올렸다", ["그림 올리기", "send"], ["이슈 열기", "issue"], True),        # 「안 정함」 새 이슈는 띄우지 않는다
    ("token", {"dest": _DEST, "status": 403, "body": {"error": "토큰 불일치"}}, "화면이 낡았다", ["새로고침", "reload"], None, False),
    ("other", {"dest": _DEST, "status": 409, "body": {"error": "닫힌 이슈다"}}, "보내지 못했다", ["다른 곳 고르기", "other"], _AGAIN, False),
    # 관제소가 쓰지 않은 답(끊긴 200, 중간 서버의 502)은 갔는지 모르는 것이다. 관제소가 쓴 502 는 까닭을 말한다
    ("lost", {"dest": _DEST, "status": 200, "body": None}, "보내졌는지 모른다", ["대화에서 확인", "talk"], _AGAIN, False),
    ("lost", {"dest": _DEST, "status": 502, "body": None}, "보내졌는지 모른다", ["대화에서 확인", "talk"], _AGAIN, False),
    ("other", {"dest": _DEST, "status": 502, "body": {"error": "세션 목록을 못 물어봤다"}}, "보내지 못했다", ["다른 곳 고르기", "other"], _AGAIN, False),
    # 세션에는 갔는데 기록만 못 남긴 500 과 관제소가 쓰지 않은 500 — 받지 않았다고 하지 않는다. 까닭을 적은 500 은 그대로 말한다
    ("lost", {"dest": _DEST, "status": 500, "body": {"error": "글은 갔는데 기록을 못 남겼다", "mid": "m1"}}, "보내졌는지 모른다", ["대화에서 확인", "talk"], _AGAIN, False),
    ("lost", {"dest": _DEST, "status": 500, "body": None}, "보내졌는지 모른다", ["대화에서 확인", "talk"], _AGAIN, False),
    ("lost", {"dest": "new", "status": 500, "body": None}, "보내졌는지 모른다", ["이슈 목록에서 확인", "list"], _AGAIN, False),
    ("other", {"dest": _DEST, "status": 500, "body": {"error": "첨부를 저장하지 못했다"}}, "보내지 못했다", ["다른 곳 고르기", "other"], _AGAIN, False),
    # 만들다 저장소 오류가 나도 번호가 왔으면 이슈는 있다 — 다시 만들지 않는다
    ("launch", {"dest": "new", "status": 500, "body": {"issue": 7, "launched": False, "why": "x"}}, "#7 를 만들었지만 세션을 못 띄웠다",
     ["세션 다시 띄우기", "send"], ["이슈 열기", "issue"], True),
    # 이미 담긴 글을 이어 보내다 실패하면 잠긴 채이고 다른 곳을 고르게 하지 않는다
    ("busy", {"dest": _DEST, "status": 503, "body": None, "kept": {"iid": 2393, "mid": "m1"}}, "보내지 못했다", _AGAIN, None, True),
    ("other", {"dest": _DEST, "status": 409, "body": {"error": "그 글을 못 찾았다"}, "kept": {"iid": 2393, "mid": "m1"}}, "보내지 못했다",
     ["대화 열기", "talk"], _AGAIN, True),
    ("lost", {"dest": "new", "net": True, "status": 0, "body": None, "kept": {"iid": 7}}, "보내졌는지 모른다", ["이슈에서 확인", "issue"], _AGAIN, True),
]


def test_error_table():
    got = _pure("[" + ",".join("P.errorOf(" + json.dumps(a) + ")" for _c, a, *_r in _ERRORS) + "]")
    for (code, arg, title, main, side, lock), e in zip(_ERRORS, got):
        assert (e["code"], e["title"], e["main"], e["side"], e["lock"]) == (code, title, main, side, lock), arg
    text = {e["code"]: e["text"] for e in reversed(got)}
    assert text["busy"] == "연결이 몰려 있거나 관제소가 연결돼 있지 않다. 글과 그림은 그대로다. 저절로 다시 보내지 않는다."
    assert text["relay"] == "세션이 바뀌는 중이다. 글과 그림은 대화에 남겨 두었고, 새 세션이 뜬 뒤 「다시 보내기」를 누르면 넘어간다."
    assert text["lost"] == "답을 받기 전에 연결이 끊겼다. 다시 보내면 두 번 갈 수 있다."
    assert text["launch"] == "글과 그림은 그 이슈에 담겼다. 다시 눌러도 이슈를 또 만들지 않는다."
    assert text["token"] == "화면을 새로고침한 뒤 다시 보낸다. 글은 남는다."
    assert text["other"] == "닫힌 이슈다"
    e = _pure("P.errorOf({empty:true})")
    assert (e["code"], e["title"], e["text"], e["main"], e["lock"]) == ("empty", "요청이 비었다", "무엇을 고치면 좋을지 한 줄 적는다.", None, False)


def _text(**kw):
    return _pure("P.errorOf(" + json.dumps({"dest": "new", "status": 200, **kw}) + ").text")


def test_server_reason_follows_the_fixed_text():
    kept = "다시 눌러도 이슈를 또 만들지 않는다."
    assert _text(body={"issue": 7, "launched": False, "why": "띄우기 전 경고가 섰다"}) == f"글과 그림은 그 이슈에 담겼다. {kept} 까닭: 띄우기 전 경고가 섰다"
    assert _text(body={"issue": 7, "launched": False, "why": ""}) == f"글과 그림은 그 이슈에 담겼다. {kept}"
    bad = {"issue": 7, "launched": False, "why": "파일 1개를 올리지 못했다", "failed": [{"name": "a.jpg", "why": "25MB 를 넘는다"}]}
    assert _text(body=bad) == f"글은 그 이슈에 담겼고 세션은 아직 띄우지 않았다. {kept} 까닭: 25MB 를 넘는다"
    assert _text(body={"issue": 7, "launched": False}, pic=True) == f"글은 그 이슈에 담겼고 세션은 아직 띄우지 않았다. {kept}"


def test_unknown_outcome_never_promises_a_single_send():
    """기록을 못 남긴 다시 보내기는 서버도 거르지 못한다 — 담긴 글이어도 두 번 갈 수 있다고 말한다."""
    body = {"error": "글은 갔는데 기록을 못 남겼다", "mid": "m2"}
    for kept in (None, {"iid": 2393, "mid": "m1"}):
        assert _text(dest=_DEST, status=500, body=body, kept=kept) == "보낸 뒤에 관제소에서 오류가 났다. 다시 보내면 두 번 갈 수 있다. 까닭: 글은 갔는데 기록을 못 남겼다"
    assert _text(dest=_DEST, status=500, body=None) == "관제소가 오류로 답했다(500). 다시 보내면 두 번 갈 수 있다."
    assert _text(dest=_DEST, status=500, body=None, kept={"iid": 2393, "mid": "m1"}) == "관제소가 오류로 답했다(500). 다시 눌러도 같은 글이 두 번 가지 않는다."


def test_keeper_errors_never_call_it_sent_or_safe_to_repeat():
    """담당자에게 보낸 것 — 8절 아래 줄. 서버가 안 받은 것과 그림을 못 담은 것은 이슈가 이미 있어 잠그고, 다시 보내는 단추가 없다."""
    def e(**kw):
        r = _pure("P.errorOf(" + json.dumps({"dest": "keeper", "status": 200, "pic": True, **kw}) + ")")
        return r["code"], r["title"], r["text"], r["main"], r["side"], r["lock"]
    go, stay = ["이슈 열기", "issue"], "내 콘솔의 이슈로 남았고 저절로 다시 가지 않는다. 담당자에게 직접 알린다."
    no = {"ok": False, "issue": 20112, "team": "refused", "uploaded": ["a"], "failed": [], "why": "팀 이슈가 아니다"}
    assert e(body=no) == ("refused", "담당자에게 가지 않았다", f"팀 서버가 받지 않았다. 글과 그림은 {stay} 까닭: 팀 이슈가 아니다", go, None, True)
    assert e(body={**no, "why": ""}, pic=False)[2] == f"팀 서버가 받지 않았다. 글은 {stay}"
    bad = {"ok": False, "issue": 150, "team": "sent", "uploaded": [], "failed": [{"name": "a", "why": "0 바이트"}], "why": ""}
    assert e(body=bad) == ("nopic", "그림을 담지 못했다", "글은 #150 로 담당자에게 보냈다. 그림은 그 이슈를 열어 붙인다. 까닭: 0 바이트", go, None, True)
    assert e(body={**bad, "team": "queued"})[2] == "글은 내 콘솔에 담아 두었고, 팀 서버에 닿으면 저절로 간다. 그림은 그 이슈를 열어 붙인다. 까닭: 0 바이트"
    fix = "팀 서버가 연결 토큰을 받지 않는다."
    assert e(body={**bad, "team": "queued", "why": fix})[2] == f"글은 내 콘솔에 담아 두었다. {fix} 그림은 그 이슈를 열어 붙인다. 까닭: 0 바이트"
    assert e(body={**bad, "team": "picrefused", "uploaded": ["a"], "failed": [], "why": "413 상한"}) == (
        "nopic", "#150 로 글만 보냈다", "팀 서버가 그림을 받지 않았다. 그림은 저절로 다시 가지 않는다. 까닭: 413 상한", go, None, True)
    # 답이 끊겼거나 콘솔이 오류로 답했다 — 팀 이슈는 이미 생겼을 수 있다
    maybe = (["이슈 목록에서 확인", "list"], _AGAIN, False)
    assert e(net=True, status=0, body=None) == ("lost", "보내졌는지 모른다", "답을 받기 전에 연결이 끊겼다. 다시 보내면 두 번 갈 수 있다.", *maybe)
    assert e(status=500, body={"ok": False, "issue": None, "why": "저장소 오류"}) == (
        "lost", "보내졌는지 모른다", "관제소가 오류로 답했다(500). 다시 보내면 두 번 갈 수 있다. 까닭: 저장소 오류", *maybe)
    assert e(status=400, body={"ok": False, "why": "지금은 관제소 담당자가 없다."}) == (
        "other", "보내지 못했다", "지금은 관제소 담당자가 없다.", ["다른 곳 고르기", "other"], _AGAIN, False)


def _dests(**kw):
    return {"fields": [{"iid": 2393, "name": "관제소2", "repo": "console", "sid": "sid-a", "last": "17:36", "quote": "목록이 안 보인다", "team": False},
                       {"iid": 2431, "name": "설치지원", "repo": "other", "sid": "sid-b", "last": "", "quote": "", "team": True}],
            "here": None, "default": "field:2393", "repo": "console", "new_team": False, "launch": "opus · high", **kw}


def _sec(**kw):
    """열린 조수가 있는 목록 — 조수 줄(`sec`)이 첫 줄이고 기본값이다(이슈 #20111 결정 56)."""
    row = {"iid": 7, "name": "조수", "repo": "console", "sid": "sid-s", "last": "", "quote": "", "team": False, "sec": True}
    return _dests(**{"fields": [row, *_dests()["fields"]], "default": "field:7", **kw})


def _mate(**kw):
    """팀원 콘솔의 목록 — 관제소 담당자가 따로 있다."""
    return _dests(**{"default": "keeper", "keeper": "bob", **kw})


def test_pick_dest_keeps_draft_only_while_it_exists():
    d, here = json.dumps(_dests()), json.dumps(_dests(here={"iid": 7, "title": "t", "sid": "s", "team": False}))
    assert _pure(f"[P.pickDest({d},null),P.pickDest({d},{{dest:'field:2431'}}),P.pickDest({d},{{dest:'new'}}),P.pickDest({d},{{dest:'field:1'}}),"
                 f"P.pickDest({here},{{dest:'here:7'}})]") == ["field:2393", "field:2431", "new", "field:2393", "field:2393"]
    none = json.dumps(_dests(default=None))
    assert _pure(f"[P.pickDest({none},null),P.pickDest({none},{{dest:'field:1'}}),P.pickDest({none},{{dest:'field:2431'}})]") == [None, None, "field:2431"]


def test_labels_name_the_destination():
    d = json.dumps(_dests(here={"iid": 7, "title": "제목", "sid": "s", "team": True}))
    a, b, n, h, gone = _pure(f"['field:2393','field:2431','new','here:7','field:9'].map(function(k){{return P.labels({d},k)}})")
    assert (a["name"], a["tail"], a["send"], a["team"]) == ("관제소2 #2393", "console · 17:36 「목록이 안 보인다」", "#2393 세션에 보내기", False)
    assert (b["tail"], b["team"]) == ("other · 아직 보낸 글 없음", True)
    assert (n["name"], n["tail"], n["send"]) == ("새 이슈", "console 저장소에 만들고 바로 띄운다", "담고 세션 시작")
    assert (h["name"], h["tail"], h["send"], h["team"]) == ("#7 세션", "제목", "#7 세션에 보내기", True)
    assert gone is None
    for kw in ({}, {"keeper": "bob"}):                 # 관제소 저장소를 모르면 「안 정함」 — 기본 저장소로 간다고 하지 않는다(#20179 판 2)
        bare = _pure(f"P.labels({json.dumps(_dests(repo='', **kw))},'new')")
        assert (bare["tail"], bare["send"]) == ("만들기만 한다 · 안 정함 — 띄우기 전에 저장소를 고른다", "담기만"), kw
        assert "기본 저장소" not in bare["tail"] and "띄운다" not in bare["tail"].split(" · ")[0]


def test_new_issue_label_follows_the_start_choice():
    """「세션 바로 띄우기」를 끄면 만들기만 한다(이슈 #20485) — 저장소는 그대로 말한다. 다른 보낼 곳의 글은 안 바뀐다."""
    d, bare = json.dumps(_dests()), json.dumps(_dests(repo=""))
    on, off, field, none = _pure(f"[P.labels({d},'new',true),P.labels({d},'new',false),P.labels({d},'field:2393',false),P.labels({bare},'new',false)]")
    assert (on["tail"], on["send"]) == ("console 저장소에 만들고 바로 띄운다", "담고 세션 시작")
    assert (off["tail"], off["send"]) == ("console 저장소에 만들기만 한다", "담기만")
    assert field["send"] == "#2393 세션에 보내기" and none["tail"] == "만들기만 한다 · 안 정함 — 띄우기 전에 저장소를 고른다"


def test_secretary_row_has_its_own_label():
    """조수 줄은 서버가 준 이름 그대로(번호는 꼬리), 「조수에게 보내기」 — 기술지원 꼴(「이름 #번호」, 저장소 꼬리)이 아니다."""
    d = json.dumps(_sec())
    s, f = _pure(f"['field:7','field:2393'].map(function(k){{return P.labels({d},k)}})")
    assert (s["kind"], s["name"], s["tail"], s["send"]) == ("sec", "조수", "#7 · 아직 보낸 글 없음", "조수에게 보내기")
    assert (f["kind"], f["name"]) == ("field", "관제소2 #2393")
    assert _pure(f"P.pickDest({d},null)") == "field:7"


def test_keeper_is_a_destination_only_when_the_server_names_one():
    d, none = json.dumps(_mate()), json.dumps(_dests(keeper=""))
    k, n = _pure(f"['keeper','new'].map(function(k){{return P.labels({d},k)}})")
    assert (k["kind"], k["name"], k["tail"], k["send"], k["team"]) == ("keeper", "관제소 담당자 bob", "팀 이슈로 만들어 넘긴다", "담당자에게 보내기", True)
    assert n["tail"] == "내 콘솔에 만들고 바로 띄운다"
    assert _pure(f"[P.pickDest({d},null),P.pickDest({d},{{dest:'field:2393'}}),P.pickDest({none},{{dest:'keeper'}}),P.labels({none},'keeper')]") == [
        "keeper", "field:2393", "field:2393", None]


def test_panel_page_has_no_screensend_asset():
    url = ui.addr(ui.SCREENSEND_JS_URL)
    assert url not in ui.page("t", "<p>x</p>", chrome=False)
    html = ui.page("t", "<p>x</p>", chrome=True)
    tag = re.findall(r'<script src="' + re.escape(url) + r'"[^>]*></script>', html)
    assert len(tag) == 1 and " defer" in tag[0]
    assert html.index(ui.SHELL_JS_URL) < html.index(url)
    js = ui.shell_asset(ui.SCREENSEND_JS_URL[len("/assets/"):])[0].decode()
    assert ui.BAKE_JS in js and ui.SCREENSEND_JS in js


# ── 창 — 진짜 브라우저 ────────────────────────────────────────────────────────

# 브라우저 장면의 머리와 꼬리 — `test_screensend_entry` 가 제 장면을 사이에 끼워 같은 틀로 돈다
HEAD_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs'; import http from 'http';
const A = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const b = await chromium.launch(), out = {}, O = 'https://wd.test';
const J = (o, status = 200) => ({ status, contentType: 'application/json', body: JSON.stringify(o) });
const sleep = (n) => new Promise((k) => setTimeout(k, n));
async function fresh(opt = {}) {
  const phone = !!opt.phone;
  const ctx = await b.newContext({ ...(phone ? { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 } : { viewport: { width: 1280, height: 900 } }), ...opt.ctx });
  const page = await ctx.newPage(), s = { posts: [], gets: [], navs: [], errs: [], dests: A.dests, answer: {}, gate: null };
  page.on('pageerror', (e) => s.errs.push(String(e)));
  await ctx.addInitScript(() => { const m = URL.createObjectURL, r = URL.revokeObjectURL; window.__urls = new Set();
    URL.createObjectURL = (x) => { const u = m.call(URL, x); __urls.add(u); return u; }; URL.revokeObjectURL = (u) => { __urls.delete(u); r.call(URL, u); }; });
  if (opt.init) await ctx.addInitScript(opt.init);
  if (opt.clock) await page.clock.install();   /* 가짜 시계 — 스스로 새로 고치는 화면의 긴 기다림을 눈 깜짝할 새에 건넌다 */
  const H = opt.every ? A.html.replace(/content="2"/g, 'content="' + opt.every + '"') : A.html;
  await ctx.route('**/*', async (route) => {
    const q = route.request(), u = new URL(q.url()), p = u.pathname.replace(/^\/c\/x/, '');
    if (p.startsWith('/assets/')) { const n = p.slice(8), a = A.files[n];
      return a ? route.fulfill({ status: 200, contentType: a[1], body: Buffer.from(a[0], 'base64') }) : fs.existsSync(A.dir + '/' + n) ? route.fulfill({ path: A.dir + '/' + n }) : route.fulfill({ status: 404, body: '' }); }
    if (u.pathname.endsWith('/webpush/seen')) return route.fulfill({ status: 200, contentType: 'application/json', body: '{"ok":true}' });   /* 본 때 알림(#20072) — 보내기가 아니다 */
    if (q.method() === 'POST') {
      const fd = await new Response(q.postDataBuffer(), { headers: { 'content-type': q.headers()['content-type'] } }).formData(), f = {};
      /* 폼은 줄바꿈을 CRLF 로 싣는다 — 두 길 다 서버가 LF 로 맞춘다(sessionchat._text_field, inbox._split) */
      for (const [k, v] of fd) f[k] = typeof v === 'string' ? v.replace(/\r\n/g, '\n') : { name: v.name, type: v.type, size: v.size, head: Buffer.from(await v.arrayBuffer()).subarray(0, 3).toString('hex') };
      s.posts.push({ path: u.pathname, accept: q.headers().accept, f });
      if (s.gate) await s.gate;
      const a = s.answer[p.split('/').pop()], x = Array.isArray(a) ? a.shift() : a;
      return x === 'cut' ? route.abort('connectionreset') : route.fulfill(x || J({ ok: true, state: 'sent', mid: 'm0' }));
    }
    if (p === '/screensend/dests') { s.gets.push(u.pathname + u.search); if (s.slow) await sleep(s.slow); return route.fulfill(s.dests ? J(s.dests) : J({ error: 'x' }, 500)).catch(() => {}); }
    if (p === '/inbox/mark' && s.mark) return route.fulfill(J(s.mark));
    if (p === '/fresh' && !u.searchParams.has('move') && !u.searchParams.has('typing') && s.change) { const c = s.change; s.change = null; return route.fulfill(J(c)); }      /* 서버 변경 하나(`GET /fresh`) — 재는 줄(`move=`)과 글 쓰는 중 신호(`typing=`, 이슈 #20877)는 답을 안 읽는다 */
    if (p === '/fresh' || p === '/inbox/mark' || p.startsWith('/search') || p.endsWith('/talk/flow')) return route.fulfill({ status: 204, body: '' });
    const H1 = u.searchParams.get('wdslot') === '1' && A.slot ? A.slot[p] || A.slot['*'] : H;      /* 한 창 여러 칸의 칸 문서(`test_screensend_desk`) */
    if (q.isNavigationRequest()) {
      s.navs.push(u.pathname + u.search);
      const h = s.nav && s.nav(u.pathname + u.search, s.navs.length);   /* 이동의 답을 늦추거나(wait) 바꾼다(fulfill) — 끊긴 이동에는 답할 곳이 없다 */
      if (h) { if (h.wait) await sleep(h.wait); return route.fulfill(h.fulfill || { status: 200, contentType: 'text/html', body: H1 }).catch(() => {}); }
    }
    return route.fulfill({ status: 200, contentType: 'text/html', body: H1 });
  });
  await page.goto(O + (opt.url || '/issues?view=made'));
  const x = { ctx, page, s, phone,
    press: () => page.evaluate(() => { wdScreenSend.open(document.querySelector('.topsend')); }),
    ready: () => page.waitForFunction(() => wdScreenSend.isOpen() && !document.querySelector('.ss .spin') && !document.querySelector('.ss-box').getAnimations().length),
    open: async () => { await x.press(); await x.ready(); },
    hit: (sel) => (phone ? page.tap(sel) : page.click(sel)),
    type: (t) => page.fill('.ss textarea', t),
    main: '.ss .ss-pri', side: '.ss-f .ss-btn:not(.ss-pri)',
    toast: () => page.waitForSelector('.ss-toast.on').then(() => page.evaluate(() => { const t = document.querySelector('.ss-toast'); return [...t.querySelectorAll('.ss-m span,button')].map((e) => e.textContent); })),
    err: () => page.waitForSelector('.ss [role=alert]').then(() => x.st()),
    draft: () => page.evaluate(() => { const e = window.wdKeep.get('wd-ss-draft'); return e ? JSON.stringify(e.v) : null; }),
    st: () => page.evaluate(() => { const q = (z) => document.querySelector(z), t = (z) => { const e = q(z); return e && e.getClientRects().length ? e.textContent.trim() : null; }, ic = /^[a-z_]+(?=[^a-z_])/;
      const f = (z) => { const v = t(z); return v && v.replace(ic, '').trim(); };
      return { open: wdScreenSend.isOpen(), busy: wdScreenSend.busy(), main: f('.ss .ss-pri'), off: q('.ss .ss-pri')?.disabled, side: f('.ss-f .ss-btn:not(.ss-pri)'), err: t('.ss [role=alert] b'), why: t('.ss [role=alert] .ss-m span'),
        text: q('.ss textarea')?.value, lock: q('.ss textarea')?.readOnly, cur: t('.ss-cur .ss-nm'), list: !!t('.ss-list'), view: !!t('.ss-vh'), pic: !!q('.ss-shot img'), note: t('.ss-note'), cap: t('.ss [data-r=cap] b'),
        focus: document.activeElement.className || document.activeElement.tagName }; }) };
  return x;
}
const S = {};
"""

_SCENES = r"""
S.field = async () => {
  const x = await fresh({}), { page, s } = x;
  await x.open();
  const first = await x.st();
  const pic = await page.evaluate(async () => { const i = document.querySelector('.ss-shot img'); await i.decode(); return [i.naturalWidth, i.naturalHeight]; });
  await x.type('목록이 안 보인다');
  let go; s.gate = new Promise((k) => { go = k; });
  await page.evaluate(() => { const m = document.querySelector('.ss .ss-pri'), k = () => document.querySelector('.ss textarea').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', ctrlKey: true, bubbles: true, cancelable: true })); m.click(); m.click(); k(); k(); });
  await sleep(700);                                  /* 600ms 막이가 풀린 뒤에도 보내는 중이면 안 나간다 */
  await page.evaluate(() => document.querySelector('.ss textarea').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', ctrlKey: true, bubbles: true, cancelable: true })));
  const sending = await x.st(); go();
  const toast = await x.toast(); await sleep(400);
  return { first, pic, sending, toast, posts: s.posts, gets: s.gets, after: await x.st(), draft: await x.draft(), navs: s.navs, urls: await page.evaluate(() => __urls.size), errs: s.errs, hold: await page.evaluate(() => !!document.querySelector('[data-fresh-hold]')), x };
};
/* 열린 조수 — 소제목 없이 첫 줄, 조수 아이콘, 기술지원 소제목 밑에는 기술지원만 */
S.sec = async () => {
  const x = await fresh({}), { page, s } = x; s.dests = A.sec;
  await x.open(); const first = await x.st();
  await x.hit('.ss-cur'); const opts = await page.$$eval('.ss-opt .ss-nm,.ss-sub', (l) => l.map((e) => e.textContent));
  const ic = await page.textContent('.ss-opt[data-k="field:7"] .msr'), cur = await page.textContent('.ss-cur .msr');
  return { first, opts, ic, cur, x };
};
S.empty = async () => {
  const x = await fresh({}); await x.open(); await x.type('  \n ');
  await x.hit(x.main); const e = await x.err(); await x.type('이제 적었다');
  return { e, posts: x.s.posts.length, cleared: (await x.st()).err, x };
};
for (const phone of [false, true]) S['new' + (phone ? '390' : '')] = async () => {
  const x = await fresh({ phone }), { page, s } = x; s.answer.new = J({ ok: true, issue: 20112, title: '첫 줄 제목', uploaded: ['a'], failed: [], launched: true, talk: '/issues/20112/talk' });
  await x.open(); await x.type('첫 줄 제목\n둘째 줄'); await x.hit('.ss-cur'); const opts = await page.$$eval('.ss-opt .ss-nm,.ss-sub', (l) => l.map((e) => e.textContent));
  await x.hit('.ss-opt[data-k=new]'); const picked = await x.st(), plan = await page.$$eval('.ss-plan dd', (l) => l.map((e) => e.textContent));
  await x.hit(x.main); const toast = await x.toast(); await sleep(400); const path = await page.evaluate(() => [location.pathname, history.state]);
  await x.hit('.ss-toast button'); await page.waitForURL('**/issues/20112/talk');
  return { opts, picked, plan, posts: s.posts, toast, path, x };
};
for (const phone of [false, true]) S['newwait' + (phone ? '390' : '')] = async () => {
  const x = await fresh({ phone }), { page, s } = x; s.answer.new = J({ ok: true, issue: 20112, title: 't', uploaded: ['a'], failed: [], launched: false, waiting: true });
  await x.open(); await x.type('첫 줄 제목'); await x.hit('.ss-cur'); await x.hit('.ss-opt[data-k=new]'); await x.hit(x.main); const toast = await x.toast(); await sleep(500);
  const fit = await page.evaluate(() => { const r = document.querySelector('.ss-toast').getBoundingClientRect(), l = document.querySelector('.ss-two'); return r.left >= 0 && r.right <= innerWidth && l.scrollWidth <= l.clientWidth + 1; });
  await x.hit('.ss-toast button'); await page.waitForURL('**/issues/20112');
  return { toast, fit, posts: s.posts.length, x };
};
/* 「세션 바로 띄우기」를 끈다(#20485) — 다시 열면 켜져 있고, 끈 채 그림 올리기가 실패하면 다시 올리기만 한다 */
for (const phone of [false, true]) S['newoff' + (phone ? '390' : '')] = async () => {
  const x = await fresh({ phone }), { page, s } = x, box = () => page.$eval('[data-a=start]', (e) => [e.getAttribute('role'), e.getAttribute('aria-checked'), e.textContent.trim(), Math.round(e.getBoundingClientRect().height)]);
  s.answer.new = [J({ ok: false, issue: 20112, title: 't', uploaded: [], failed: [{ name: 'a', why: 'b' }], launched: false })];
  s.answer.file = J({ ok: true, uploaded: ['a'], failed: [] });
  await x.open(); await x.type('첫 줄 제목'); const before = await page.$('[data-a=start]'); await x.hit('.ss-cur'); await x.hit('.ss-opt[data-k=new]');
  const on = await box(), mainOn = (await x.st()).main;
  if (phone) await x.hit('[data-a=start]'); else { await page.focus('[data-a=start]'); await page.keyboard.press('Space'); }
  const off = await box(), mainOff = (await x.st()).main, held = await page.evaluate(() => document.activeElement.getAttribute('data-a'));
  await x.hit('.ss-x,[data-a=close]'); await sleep(500); await x.open(); const again = await box(); await x.hit('[data-a=start]');
  const plan = await page.$$eval('.ss-plan dd', (l) => l.map((e) => e.textContent));
  await x.hit(x.main); const e = await x.err(), retry = (await x.st()).main, locked = await page.$eval('[data-a=start]', (b) => b.disabled);
  await sleep(700); await x.hit(x.main); const toast = await x.toast();
  return { before: !!before, on, mainOn, off, mainOff, held, again, plan, e, retry, locked, toast, posts: s.posts, x };
};
/* 멈춘 턴이 아직 돌아 서버가 뒤로 들었다(이슈 #20705) */
S.afterturn = async () => {
  const x = await fresh({}), { s } = x; s.answer.sessionchat = J({ ok: true, state: 'after', mid: 'm-1' });
  await x.open(); await x.type('멈춘 뒤에 보낸다'); await x.hit(x.main); const toast = await x.toast();
  return { toast, cls: await x.page.$eval('.ss-toast', (e) => e.className), x };
};
S.newbare = async () => {
  const x = await fresh({}), { page, s } = x; s.dests = { ...A.dests, repo: '', default: null };
  s.answer.new = J({ ok: true, issue: 20112, title: '첫 줄 제목', uploaded: ['a'], failed: [], launched: false, talk: '' });
  await x.open(); await x.type('첫 줄 제목'); await x.hit('.ss-cur'); await x.hit('.ss-opt[data-k=new]');
  const picked = await x.st(), plan = await page.$$eval('.ss-plan dd', (l) => l.map((e) => e.textContent));
  await x.hit(x.main); const toast = await x.toast(); await sleep(400);
  await x.hit('.ss-toast button'); await page.waitForURL('**/issues/20112');
  return { picked, plan, posts: s.posts, toast, x };
};
S.relay = async () => {
  const x = await fresh({}), { s, page } = x; s.answer.sessionchat = J({ error: 'x', mid: 'm-7', state: 'failed', sid: 'sid-new' }, 502);
  s.answer.resend = [J({ error: 'x' }, 503), J({ ok: true, state: 'waking', mid: 'm-8' })];
  await x.open(); await x.type('세션이 바뀐다'); await x.hit(x.main); const e = await x.err(), draft = await x.draft();
  await sleep(650); await x.hit(x.side); await page.waitForFunction(() => /몰려/.test(document.querySelector('.ss [role=alert]')?.textContent || '')); const e2 = await x.st();
  await sleep(650); await x.hit(x.main); const toast = await x.toast();
  return { e, draft, e2, toast, posts: s.posts.map((p) => [p.path, p.f.sid, p.f.mid]), x };
};
/* 앞서 누른 다시 보내기가 갔는데 답이 끊겼다 */
S.resent = async () => {
  const x = await fresh({}), { s } = x; s.answer.sessionchat = J({ error: 'x', mid: 'm-7', state: 'failed' }, 502); s.answer.resend = ['cut', J({ late: 'resent' })];
  await x.open(); await x.type('두 번 누른다'); await x.hit(x.main); await x.err(); await sleep(650); await x.hit(x.side);
  await x.page.waitForFunction(() => /모른다/.test(document.querySelector('.ss [role=alert]')?.textContent || '')); const e = await x.st(); await sleep(650);
    await x.hit(x.side); const toast = await x.toast(); await sleep(400);
  const after = await x.st(); await x.hit('.ss-toast button'); await x.page.waitForURL('**/issues/2393/talk');
  return { e, toast, after, x };
};
/* 뒤로 가기로 되살아난 문서 — 진짜 서버와 진짜 뒤로 가기 캐시로 돈다(길 가로채기는 그 캐시를 끄고, 기본 headless shell 에는 그 캐시가 없다). `/issues` 는 다시 받지 않는 화면이라
   문서가 남는다 — `wdFresh.refresh` 를 걸어 그 꼴을 만든다. 되살아난 문서의 창은 탭에 적힌 글을 따른다 */
S.revived = async () => {
  const posts = [], errs = [], out = {}, srv = http.createServer((q, r) => {
    const p = new URL(q.url, 'http://x').pathname, put = (t, d) => { r.writeHead(200, { 'content-type': t }); r.end(d); };
    if (p.startsWith('/assets/')) { const n = p.slice(8), a = A.files[n];
      return a ? put(a[1], Buffer.from(a[0], 'base64')) : fs.existsSync(A.dir + '/' + n) ? put('font/woff2', fs.readFileSync(A.dir + '/' + n)) : (r.writeHead(404), r.end()); }
    if (q.method === 'POST' && q.url.includes('/webpush/seen')) { q.resume(); r.writeHead(200, { 'Content-Type': 'application/json' }); return r.end('{"ok":true}'); }
    if (q.method === 'POST') { const b = []; q.on('data', (d) => b.push(d));
      return q.on('end', () => { posts.push((/\[화면 보내기\] ([^\r\n]*)/.exec(Buffer.concat(b).toString('utf8')) || [])[1]); if (srv.cut) { srv.cut = 0; r.writeHead(502);
      return r.end('x'); } put('application/json', '{"ok":true,"state":"sent","mid":"m"}'); }); }
    if (p === '/screensend/dests') return put('application/json', JSON.stringify(A.dests));
    if (p === '/fresh' || p === '/inbox/mark' || p.startsWith('/search')) { r.writeHead(204); return r.end(); }
    put('text/html; charset=utf-8', A.html.replace('</body>', '<script>(window.wdFresh=window.wdFresh||{}).refresh=function(){};addEventListener("pageshow",function(e){window.__ps=e.persisted})</script></body>'));
  }).listen(0, '127.0.0.1');
  await new Promise((k) => srv.once('listening', k));
  /* 전체 Chromium 이 없는 머신이면 까닭을 남기고 바로 진다 — 서버가 남으면 node 가 안 끝나 시한까지 매달린다(이슈 #20785, lg) */
  const at = 'http://127.0.0.1:' + srv.address().port, b2 = await chromium.launch({ channel: 'chromium', ignoreDefaultArgs: ['--disable-back-forward-cache'] }).catch((e) => { srv.close(); throw e; }), ctx = await b2.newContext({ viewport: { width: 1280, height: 900 } }), page = await ctx.newPage();
  page.on('pageerror', (e) => errs.push(String(e))); page.setDefaultTimeout(8000);
  try {
  const open = async () => { await page.evaluate(() => wdScreenSend.open(document.querySelector('.topsend')));
    await page.waitForFunction(() => wdScreenSend.isOpen() && !document.querySelector('.ss .spin')); };
  const val = () => page.$eval('.ss textarea', (e) => e.value), shut = async () => { await page.keyboard.press('Escape'); await sleep(350);
    }, sent = () => page.waitForSelector('.ss-toast.on'), cur = () => page.textContent('.ss-cur .ss-nm');
  const back = async () => { await page.evaluate(() => { setTimeout(() => history.back(), 0); }); await page.waitForFunction(() => window.__ps === true); };
  const pick = async (k) => { await page.click('.ss-cur'); await page.click('.ss-opt[data-k="' + k + '"]'); };
  /* 다른 화면에서 덧붙인 글과 바꿔 고른 곳 */
  await page.goto(at + '/issues'); await open(); await page.fill('.ss textarea', '첫 문장'); await pick('new'); await shut();
  await page.goto(at + '/infra'); await open(); await page.fill('.ss textarea', '첫 문장. 덧붙인 문장'); await pick('field:2431'); await shut();
  await back(); await open(); out.added = [await val(), await cur()]; await page.focus('.ss textarea'); await page.keyboard.press('End'); await page.keyboard.type('!');
    out.kept = await page.evaluate(() => window.wdKeep.get('wd-ss-draft').v.text); await shut();
  /* 다른 화면에서 이미 보냈다 */
  await page.goto(at + '/infra'); await open(); await page.click('.ss .ss-pri'); await sent(); out.n = posts.length;
  await back(); await open(); out.gone = [await val(), await cur()]; await page.click('.ss .ss-pri'); await page.waitForSelector('.ss [role=alert]'); await sleep(300); out.n2 = posts.length;
  /* 창을 연 채 「대화에서 확인」으로 떠나 거기서 보내고 돌아왔다 */
  await page.fill('.ss textarea', '답이 끊긴 글'); srv.cut = 1; await sleep(650); await page.click('.ss .ss-pri');
    await page.waitForFunction(() => /모른다/.test(document.querySelector('.ss [role=alert]')?.textContent || '')); await sleep(650);
  await page.click('.ss .ss-pri'); await page.waitForURL('**/talk'); await open(); out.talk = await val(); await page.click('.ss .ss-pri'); await sent(); out.n3 = posts.length;
  await back(); out.open = [await page.evaluate(() => wdScreenSend.isOpen()), await val(), await page.locator('.ss [role=alert]').count()];
    await page.click('.ss .ss-pri'); await sleep(300); out.n4 = posts.length;
  } finally { await b2.close(); srv.close(); srv.closeAllConnections(); }
  return { ...out, x: { s: { errs }, ctx: { close() {} } } };
};
/* 탭 저장소를 못 쓴다 — 같은 쪽에서 닫았다 열면 글과 고른 곳이 남는다. 쓰기만 막힌 것(꽉 참)과 읽기까지 막힌 것 */
for (const how of ['setItem', 'all']) S['nostore' + how] = async () => {
  const x = await fresh({ init: how === 'all' ? () => Object.defineProperty(window, 'sessionStorage', { get() { throw new Error('막힘');
    } }) : () => { Storage.prototype.setItem = () => { throw new Error('꽉 참'); }; } });
  await x.open(); await x.type('저장 못 하는 글'); await x.hit('.ss-cur'); await x.hit('.ss-opt[data-k="field:2431"]'); await x.hit('.ss [data-a=close]'); await x.open(); const again = await x.st();
  await x.hit(x.main); await x.toast(); await sleep(400); await x.open(); return { again, after: await x.st(), x };
};
/* 사외 길 로그인이 풀렸다 — 보낸 것이 로그인 화면으로 돌려보내진다. 돌려보내도 관제소의 JSON 이 오면 그 답이다 */
S.login = async () => {
  const x = await fresh({}), { page } = x, hop = (o) => page.evaluate((o) => { const f = window.__f = window.__f || fetch;
    window.fetch = (u, i) => !i || i.method !== 'POST' ? f(u, i) : Promise.resolve(Object.defineProperty(new Response(o, { status: 200 }), 'redirected', { value: true })); }, o);
  await hop('<!doctype html><title>로그인</title>'); await x.open(); await x.type('로그인이 풀렸다'); await x.hit(x.main); const e = await x.err(), draft = await x.draft();
  await hop('{"ok":true,"state":"sent","mid":"m"}'); await x.hit('.ss [data-a=close]'); await x.open(); await sleep(650); await x.hit(x.main); return { e, draft, toast: await x.toast(), x };
};
S.relayclose = async () => {
  const x = await fresh({}), { s, page } = x; s.answer.sessionchat = J({ error: 'x', mid: 'm-7', state: 'failed' }, 502);
  await x.open(); await x.type('남은 글'); await x.hit(x.main); await x.err();
  /* 빠른 실패로 주 단추가 「대화 열기」가 됐을 때 잇단 둘째 누름은 그 일을 하지 않는다 */
  await page.evaluate(() => document.querySelector('.ss .ss-pri').click()); const stay = s.navs.length;
  await x.hit('.ss [data-a=close]'); await x.open();
  return { stay, again: await x.st(), x };
};
S.lost = async () => {
  const x = await fresh({}), { s } = x; s.answer.sessionchat = 'cut';
  await x.open(); await x.type('답이 끊긴다'); await x.hit(x.main); const e = await x.err(); await sleep(1500);
  const n = s.posts.length; await x.page.keyboard.press('Control+Enter'); await sleep(100);
  const n2 = s.posts.length; await x.hit('.ss [data-a=close]'); await x.open();
  return { e, n, n2, draft: await x.draft(), again: await x.st(), x };
};
S.launch = async () => {
  const x = await fresh({}), { s } = x; s.answer.new = J({ ok: false, issue: 20112, title: 't', uploaded: ['a'], failed: [], launched: false, why: 'x' });
  s.answer.session = [J({ ok: false, issue: 20112, launched: false, why: A.xss }, 409), 'cut', J({ ok: true, issue: 20112, launched: true, talk: '/issues/20112/talk' })];
  await x.open(); await x.type('띄우기 실패'); await x.hit('.ss-cur'); await x.hit('.ss-opt[data-k=new]'); await x.hit(x.main);
  const e = await x.err(), draft = await x.draft(); await sleep(650); await x.hit(x.main); await sleep(650); const e2 = await x.err();
  await x.hit(x.main); await x.page.waitForFunction(() => /모른다/.test(document.querySelector('.ss [role=alert]')?.textContent || '')); const e3 = await x.st(); await sleep(650);
  await x.hit(x.side); const toast = await x.toast();
  return { e, draft, e2, e3, toast, posts: s.posts.map((p) => p.path), sess: s.posts[1].f, x };
};
S.upload = async () => {
  const x = await fresh({}), { s } = x; s.answer.new = J({ ok: false, issue: 20112, title: 't', uploaded: [], failed: [{ name: 'a', why: 'b' }], launched: false });
  s.answer.file = [J({ ok: false, uploaded: [], failed: [{ name: 'a', why: '0 바이트 파일이다' }] }), J({ error: '첨부를 저장하지 못했다' }, 500), J({ ok: true, uploaded: ['a'], failed: [] })]; s.answer.session = J({ ok: true, issue: 20112, launched: true });
  await x.open(); await x.type('그림 실패'); await x.hit('.ss-cur'); await x.hit('.ss-opt[data-k=new]'); await x.hit(x.main);
  const e = await x.err(); await sleep(650); await x.hit(x.main); await sleep(650); const e2 = await x.err(); await x.hit(x.main); await sleep(650);
    const e3 = await x.err(); await x.hit(x.main); const toast = await x.toast();
  return { e, e2, e3, toast, posts: s.posts.map((p) => p.path), file: s.posts[1].f.file, once: s.posts[1].f.once, x };
};
S.timeout = async () => {
  /* 보낼 곳 목록(`/screensend/dests`)은 가짜 시계 밖의 진짜 fetch 다 — 오기 전 주 단추는 「보내기」라, 읽기 전에 목록이 선 것(`.ss-cur` 에 도는
     아이콘이 없다)을 진짜 시간으로 기다린다. 답을 늦춰(`slow`) 부하 때 늦게 오는 목록을 늘 잰다(이슈 #20293 게이트 빨강) */
  const x = await fresh({}), { page, s } = x, listed = () => page.waitForSelector('.ss-cur:not(:has(.spin))'); await page.clock.install(); s.slow = 600;
  /* 시계를 세워 두지 않으면 진짜 시간도 함께 흘러, 부하 때 누르고 읽는 사이에 찍기 시한이 지난다 */
  await page.clock.pauseAt(new Date(Date.now() + 60000));
  await page.evaluate(() => { window.__bake = wdBake; window.__n = 0; window.wdBake = () => { __n++; return new Promise((k) => { window.__late = k; }); }; });
  await x.press(); await x.press(); const spin = await page.evaluate(() => [document.querySelector('.topsend .msr').textContent, document.querySelector('.topsend').getAttribute('aria-busy'), wdScreenSend.busy(), __n]);
  await page.clock.runFor(4900); const before = await x.st(); await page.clock.runFor(600); await listed(); const at5 = await x.st();
  const back = await page.evaluate(() => [document.querySelector('.topsend .msr').textContent, document.querySelector('.topsend').hasAttribute('aria-busy')]);
  await page.evaluate(() => __late({ blob: new Blob(['x']), url: URL.createObjectURL(new Blob(['x'])), w: 1, h: 1, masked: 0 })); await page.clock.runFor(100);
    const late = [await x.st(), await page.evaluate(() => __urls.size)];
  /* 다시 찍기 — 쓰던 글과 고른 곳이 남는다 */
  await x.type('못 찍었다'); await x.hit('.ss-cur'); await x.hit('.ss-opt[data-k="field:2431"]');
  await page.evaluate(() => { window.wdBake = __bake; }); await x.hit('.ss [data-a=again]'); await page.waitForSelector('.ss-shot img'); await page.clock.runFor(400); await listed(); const again = await x.st();
  await page.evaluate(() => { window.wdBake = () => Promise.reject(new Error('x')); }); await x.hit('.ss [data-a=close]'); await x.press(); await page.clock.runFor(400);
    const failed = await x.st(); await x.hit(x.main); await x.toast();
  return { spin, before, at5, back, late, again, failed, posts: s.posts, x };
};
S.draft = async () => {
  const x = await fresh({ url: '/issues/7' }), { page, s } = x; s.dests = { ...A.dests, here: { iid: 7, title: '지금 이슈', sid: 'sid-h', team: false } };
  await x.open(); await x.type('쓰던 글'); await x.hit('.ss-cur'); await x.hit('.ss-opt[data-k="field:2431"]'); await page.reload(); await x.open(); const kept = await x.st();
  await x.hit('.ss-cur'); await x.hit('.ss-opt[data-k="here:7"]'); await x.hit('.ss [data-a=close]'); await x.open(); const here = (await x.st()).cur;
    await page.reload(); await x.open(); const moved = (await x.st()).cur;
  await x.hit(x.main); await x.toast(); const gone = await x.draft(); await sleep(400); await page.reload(); await x.open();
  return { kept, here, moved, gone, blank: await x.st(), gets: s.gets, x };
};
S.window = async () => {
  const x = await fresh({}), { page, ctx } = x, KEY = 'wd.draft::wd-ss-draft';
  const other = await ctx.newPage(); await other.goto(O + '/issues?view=made');          /* 새 창 — 탭 저장소가 비어 있다 */
  const open = async (p) => { await p.evaluate(() => wdScreenSend.open(document.querySelector('.topsend')));
    await p.waitForFunction(() => wdScreenSend.isOpen() && !document.querySelector('.ss .spin') && !document.querySelector('.ss-box').getAnimations().length); };
  const val = (p) => p.$eval('.ss textarea', (e) => e.value), out = {};
  await x.open(); await x.type('창을 바꿔도 남는 글'); await x.hit('.ss [data-a=close]');
  await open(other); out.other = await val(other);
  await other.evaluate(() => { localStorage.clear(); sessionStorage.setItem('wd-ss-draft', JSON.stringify({ text: '옛 탭 초안', dest: null })); });
  await other.reload(); await open(other);
  out.old = [await val(other), await other.evaluate(() => sessionStorage.getItem('wd-ss-draft')), await other.evaluate((k) => !!localStorage.getItem(k), KEY)];
  await other.evaluate((k) => localStorage.setItem(k, JSON.stringify({ v: { text: '오래된 글', dest: null }, at: Date.now() - 15 * 86400000 })), KEY);
  await other.reload(); await open(other); out.stale = await val(other);
  /* 이 창은 펴 두기만 했고 다른 창이 보냈다 */
  await other.fill('.ss textarea', '저쪽에서 보낼 글'); await x.open(); out.same = await x.st().then((t) => t.text);
  await sleep(650); await other.click('.ss .ss-pri'); await other.waitForSelector('.ss-toast.on'); await sleep(300);
  out.gone = (await x.st()).text;
  /* 이 창에서 따로 고치는 글은 다른 창이 갈아 끼우지 않는다 */
  await x.type('이쪽에서 쓰는 글'); await open(other); await other.fill('.ss textarea', '저쪽에서 쓰는 글'); await sleep(300);
  out.mine = (await x.st()).text;
  /* 보낼 곳만 고르고 보낸다 — 저쪽이 나중에 쓴 글은 남는다 */
  await x.hit('.ss-cur'); await x.hit('.ss-opt[data-k="field:2431"]'); const now = () => page.evaluate((k) => JSON.parse(localStorage.getItem(k) || '{"v":{}}').v.text, KEY); out.later = [await now()];
  await sleep(650); await x.hit(x.main); await x.toast(); out.later.push(await now(), await val(other));
  /* 저쪽이 이 창의 글을 이어 써서 보냈다 — 보낼 곳만 골라서는 앞부분이 되살아나지 않는다. 다 지우고 딴 글을 보냈으면 이 창의 글이 다시 적힌다 */
  const send2 = async (...t) => { await other.evaluate(() => window.wdKeep.del('wd-ss-draft')); await other.reload(); await x.open(); await x.type('이 창의 글'); await open(other);
    for (const v of t) { await other.fill('.ss textarea', v); await sleep(150); }
    await sleep(650); await other.click('.ss .ss-pri'); await other.waitForSelector('.ss-toast.on'); await sleep(300);
    await x.hit('.ss-cur'); await x.hit('.ss-opt[data-k="new"]'); const r = [(await x.st()).text, (await now()) || null]; await x.hit('.ss [data-a=close]'); return r; };
  out.sent = await send2('이 창의 글을 이어 쓴 것'); out.unsent = await send2('', '딴 글');
  return { ...out, x };
};
S.back = async () => {
  const x = await fresh({ phone: true }), { page, s } = x, r = []; await page.goto(O + '/issues?second=1');
  const step = async () => { const t = await x.st(); r.push([t.view, t.list, t.open]); }, back = async () => { await page.evaluate(() => history.back()); await sleep(500); };
  await x.open(); const focus = (await x.st()).focus; await x.hit('.ss-cur'); await page.evaluate(() => { document.querySelector('.ss-box').scrollTop = 0; }); await x.hit('.ss-zoom'); await step();
  await back(); await step(); await back(); await step(); await back(); await step();
  const n = s.navs.length, url = page.url();
  /* 단추로 닫으면 쌓은 칸이 남지 않는다 — 다음 뒤로 가기는 앞 쪽이다 */
  await x.open(); await x.hit('.ss-cur'); await page.evaluate(() => { document.querySelector('.ss-box').scrollTop = 0; }); await x.hit('.ss [data-a=close]');
    await sleep(500); const st = await page.evaluate(() => history.state);
  /* 밑에 열린 시트는 창이 닫혀도 그대로다 */
  await page.evaluate(() => esqSheet.open('<p>밑의 시트</p>')); await x.open(); await back();
    const sheet = await page.evaluate(() => [wdScreenSend.isOpen(), esqSheet.isOpen()]); await back(); const sheet2 = await page.evaluate(() => esqSheet.isOpen());
  /* 연 채 새로고침 — 빈 칸을 걷는다 */
  await x.open(); await page.reload(); await sleep(500); const reloaded = await page.evaluate(() => history.state);
  await page.goBack(); return { focus, r, n, url, st, sheet, sheet2, reloaded, prev: page.url(), x };
};
S.escape = async () => {
  const x = await fresh({}), { page } = x, r = []; await x.open(); await x.hit('.ss-cur'); await page.evaluate(() => { document.querySelector('.ss-box').scrollTop = 0; }); await x.hit('.ss-zoom');
  for (let i = 0; i < 4; i++) { const t = await x.st(); r.push([t.view, t.list, t.open, t.focus]); await page.keyboard.press('Escape'); await sleep(50); }
  await x.open(); const seen = []; for (let i = 0; i < 12; i++) { await page.keyboard.press('Tab'); seen.push(await page.evaluate(() => !!document.activeElement.closest('.ss-box'))); }
  return { r, seen, state: await page.evaluate(() => history.state), x };
};
S.drag = async () => {
  const x = await fresh({ phone: true }), { page } = x, o = {};
  /* 놓은 뒤 스프링이 끝자리에 닿을 때까지 — 닿으면 `dragging` 을 걷는다(닫힘은 그 앞에 숨긴다). 고정 시간을 재면 부하 때 도는 중을 읽는다 */
  const settled = () => page.waitForFunction(() => !document.querySelector('.ss-box').classList.contains('dragging'), null, { timeout: 10000 });
  const pull = async (d, ms, n = 8) => { await x.open(); const g = await page.locator('.ss-grip').boundingBox(), X = 195, Y = g.y + 10; await page.mouse.move(X, Y); await page.mouse.down();
    for (let i = 1; i <= n; i++) { await page.mouse.move(X, Y + d * i / n); await sleep(ms / n); } await page.mouse.up(); await settled();
    const r = await page.evaluate(() => [wdScreenSend.isOpen(), document.querySelector('.ss-box').style.transform]); if (r[0]) { await x.hit('.ss [data-a=close]'); await sleep(400); } return r; };
  o.p40 = await pull(40, 80); o.slow80 = await pull(80, 1600); o.fling80 = await pull(80, 0, 2); o.p300 = await pull(300, 1600);
  /* 놓은 뒤 — 닫힘은 스프링이 끝까지 내려온 뒤에 숨긴다(이슈 #20186): 놓은 직후는 아직 열린 채 inline 으로 내려가는 중이다 */
  await x.open(); { const g = await page.locator('.ss-grip').boundingBox(), X = 195, Y = g.y + 10; await page.mouse.move(X, Y); await page.mouse.down();
    for (let i = 1; i <= 8; i++) { await page.mouse.move(X, Y + 300 * i / 8); await sleep(200); } await page.mouse.up(); }
  o.mid = await page.evaluate(() => new Promise((k) => requestAnimationFrame(() => k([wdScreenSend.isOpen(), /^translateY\(/.test(document.querySelector('.ss-box').style.transform)]))));
  await settled(); o.end = await page.evaluate(() => [wdScreenSend.isOpen(), document.querySelector('.ss-box').style.transform]);
  return { ...o, x };
};
S.team = async () => {
  const x = await fresh({}), { page, s } = x; await x.open(); const mine = (await x.st()).note; await x.hit('.ss-cur'); await x.hit('.ss-opt[data-k="field:2431"]'); const team = (await x.st()).note;
  await x.hit('.ss-zoom'); const head = await page.textContent('.ss-vh span'), same = await page.evaluate(() => document.querySelector('.ss-vb img').src === document.querySelector('.ss-shot img').src);
  await x.hit('.ss-vh [data-a=drop]'); const dropped = await x.st(); await x.hit('.ss-cur'); await x.type('뺐다'); await x.hit('.ss-opt[data-k="field:2431"]'); await x.hit(x.main); await x.toast();
  s.dests = { ...A.dests, default: 'new', new_team: true }; await sleep(400); await x.open(); const neu = (await x.st()).note; await x.hit('.ss-zoom');
    const neuHead = await page.textContent('.ss-vh span');
  return { mine, team, head, same, dropped, body: s.posts[0].f, neu, neuHead, x };
};
/* 팀원 창 — 담당자에게. 답 네 갈래는 알림 셋과 오류 하나다 */
for (const phone of [false, true]) S['keeper' + (phone ? '390' : '')] = async () => {
  const x = await fresh({ phone }), { page, s } = x; s.dests = A.mate;
    s.answer.new = J({ ok: true, issue: 150, team: 'sent', keeper: 'bob', title: 't', uploaded: ['a'], failed: [], launched: false });
  await x.open(); const first = await x.st(); await x.type('팀원의 요청\n둘째 줄'); const plan = await page.$$eval('.ss-plan dt,.ss-plan dd', (l) => l.map((e) => e.textContent));
  await x.hit('.ss-zoom'); const head = await page.textContent('.ss-vh span'); await x.hit('.ss-vh [data-a=vclose]');
  await x.hit('.ss-cur'); const opts = await page.$$eval('.ss-opt .ss-nm,.ss-sub', (l) => l.map((e) => e.textContent)), ic = await page.textContent('.ss-opt[data-k=keeper] .msr'); await x.hit('.ss-opt[data-k=keeper]');
  let go; s.gate = new Promise((k) => { go = k; });
  await page.evaluate(() => { const m = document.querySelector('.ss .ss-pri'), k = () => document.querySelector('.ss textarea').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', ctrlKey: true, bubbles: true, cancelable: true })); m.click(); m.click(); k(); k(); });
  await sleep(700); await page.evaluate(() => document.querySelector('.ss textarea').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', ctrlKey: true, bubbles: true, cancelable: true }))); go();
  const toast = await x.toast(), draft = await x.draft(); await sleep(400); const path = await page.evaluate(() => location.pathname); await x.hit('.ss-toast button');
    await page.waitForURL('**/issues/150');
  return { first, plan, head, opts, ic, posts: s.posts, toast, draft, path, x };
};
S.keeperlate = async () => {
  const x = await fresh({}), { page, s } = x, r = []; s.dests = A.mate;
  for (const [team, issue, why] of [['queued', 20112, ''], ['queued', 20112, A.xss], ['piclate', 150, '']]) {
    s.answer.new = J({ ok: true, issue, team, why, keeper: 'bob', uploaded: ['a'], failed: [] }); await x.open(); await x.type('늦게 간다'); await sleep(650); await x.hit(x.main);
    r.push([await x.toast(), await page.evaluate(() => [document.querySelector('.ss-toast').className, document.querySelector('.ss-toast .msr').textContent]), await x.draft()]); await sleep(400);
  }
  await x.hit('.ss-toast button'); await page.waitForURL('**/issues/150'); return { r, n: s.posts.length, x };
};
S.keeperno = async () => {
  const x = await fresh({}), { page, s } = x; s.dests = A.mate; s.answer.new = J({ ok: false, issue: 20112, team: 'refused', keeper: 'bob', uploaded: ['a'], failed: [], why: A.xss });
  await x.open(); await x.type('안 받는다'); await x.hit(x.main); const e = await x.err(), draft = await x.draft(), plan = await page.locator('.ss-plan').count();
    await sleep(650); await page.keyboard.press('Control+Enter'); await sleep(200);
  const n = s.posts.length, imgs = await page.evaluate(() => [document.querySelectorAll('.ss [role=alert] img').length, window.__x || 0]);
  await x.hit('.ss [data-a=close]'); await x.open(); const again = await x.st(); await x.type('다시'); await sleep(650); await x.hit(x.main); await x.err();
    await sleep(650); await x.hit(x.main); await page.waitForURL('**/issues/20112');
  return { e, draft, plan, n, imgs, again, posts: s.posts.map((p) => p.path), x };
};
/* 팀 이슈는 생겼는데 답이 끊겼다 */
S.keeperlost = async () => {
  const x = await fresh({}), { page, s } = x; s.dests = A.mate; s.answer.new = ['cut', J({ ok: false, issue: null, why: '저장소 오류' }, 500)];
  await x.open(); await x.type('답이 끊긴다'); await x.hit(x.main); const e = await x.err(); await sleep(1500); const n = s.posts.length;
    await page.keyboard.press('Control+Enter'); await sleep(100); const n2 = s.posts.length;
  await x.hit(x.side); await page.waitForFunction(() => /500/.test(document.querySelector('.ss [role=alert]')?.textContent || ''));
    const e2 = await x.st(), draft = await x.draft(); await sleep(650); await x.hit(x.main); await page.waitForURL('**/issues');
  return { e, n, n2, e2, draft, posts: s.posts.map((p) => [p.path, p.f.to]), same: s.posts[0].f.files.name === s.posts[1].f.files.name, x };
};
S.keepernopic = async () => {
  const x = await fresh({}), { page, s } = x; s.dests = A.mate; s.answer.new = J({ ok: true, issue: 150, team: 'sent', keeper: 'bob', uploaded: [], failed: [] });
  await x.open(); await x.hit('.ss-del'); await x.type('글만'); const plan = await page.$$eval('.ss-plan dd', (l) => l.map((e) => e.textContent)); await x.hit(x.main);
    await x.toast(); return { plan, f: s.posts[0].f, x };
};
/* 마킹 메모 상자의 한 줄 — 팀원 콘솔에만 */
for (const mate of [true, false]) S['markbox' + mate] = async () => {
  const x = await fresh({}), { page, s } = x; s.mark = { group: null, n: 0, ...(mate ? { keeper: true } : {}) }; await page.reload(); await page.waitForLoadState('networkidle');
  await page.keyboard.press('m'); await page.click('#list .row >> nth=2'); await page.waitForSelector('.markbox');
    return { t: await page.evaluate(() => { const e = document.querySelector('.markbox .marknote'); return e && e.getClientRects().length ? e.textContent : null; }), x };
};
S.xss = async () => {
  const x = await fresh({ init: () => document.addEventListener('DOMContentLoaded', () => { document.querySelector('.top h1').textContent = '<img src=x onerror=window.__x=1>'; }) }), { page, s } = x, X = A.xss;
  s.dests = { ...A.dests, fields: [{ ...A.dests.fields[0], name: X, quote: X, repo: X }], here: { iid: 7, title: X, sid: 's', team: false }, repo: X, launch: X };
    s.answer.sessionchat = J({ error: X }, 409);
  s.answer.new = J({ ok: true, issue: 5, title: X, launched: true, uploaded: ['a'], failed: [] });
  await x.open(); await x.type(X + '\n둘째'); await x.hit('.ss-cur');
    const shown = await page.$$eval('.ss-opt .ss-nm,.ss-opt .ss-tl,.ss-scr', (l) => l.map((e) => e.textContent)); await x.hit('.ss-opt >> nth=1'); await x.hit(x.main);
    const e = await x.err();
  await sleep(650); await x.hit(x.main); await page.waitForSelector('.ss-list'); await x.hit('.ss-opt[data-k=new]');
    const imgs = await page.evaluate(() => document.querySelectorAll('.ss img').length); await x.hit(x.main); const toast = await x.toast(); await sleep(100);
  return { shown, why: e.why, imgs, toast, timgs: await page.evaluate(() => document.querySelectorAll('.ss-toast img').length), hit: await page.evaluate(() => window.__x || 0), x };
};
/* 목록이 늦게 온다 — 쓰던 글 칸과 커서가 그대로다 */
S.slow = async () => {
  const x = await fresh({}), { page, s } = x; s.slow = 900; await x.press(); await page.waitForSelector('.ss.on'); const wait = await x.st(); await page.keyboard.type('쓰는 중');
  await page.evaluate(() => { window.__ta = document.activeElement; __ta.setSelectionRange(1, 1); }); await page.waitForFunction(() => !document.querySelector('.ss-cur .spin'));
  return { wait, came: await x.st(), same: await page.evaluate(() => [document.activeElement === __ta, __ta.selectionStart]), x };
};
/* 관제소 저장소를 안 둔 콘솔 — 서버가 기본값을 비웠다 */
S.nodefault = async () => {
  const x = await fresh({}), { s, page } = x; s.dests = { ...A.dests, default: null }; await x.open(); await x.type('어디로 보낼까'); const first = await x.st();
  await page.keyboard.press('Control+Enter'); await sleep(200); const n = s.posts.length; await x.hit('.ss [data-a=close]'); await x.open(); const again = await x.st();
  await x.hit('.ss-cur'); await x.hit('.ss-opt[data-k="field:2431"]'); const picked = await x.st(); await x.hit(x.main); await x.toast(); return { first, n, again, picked, to: s.posts[0].path, x };
};
S.listfail = async () => {
  const x = await fresh({}), { s, page } = x; s.dests = null; await x.open(); const bad = await x.st(); s.dests = A.dests; await x.hit('.ss [data-a=relist]');
    await x.ready(); const good = await x.st();
  await x.hit('.ss [data-a=close]'); s.dests = null; await x.open(); await x.type('목록 없이'); await x.hit('.ss-opt[data-k=new]');
    const neu = await x.st(), plan = await page.$$eval('.ss-plan dd', (l) => l.map((e) => e.textContent)); await x.hit('.ss-zoom');
    const head = await page.textContent('.ss-vh span'); await x.hit('.ss-vh [data-a=drop]'); const nopic = await x.st(); s.answer.new = J({ issue: 9, launched: true });
    await x.hit(x.main); await x.toast();
  return { bad, good, neu, plan, head, nopic, sent: Object.keys(s.posts[0].f), x };
};
/* 세션이 막 끝나 목록이 낡았다 */
S.stale = async () => {
  const x = await fresh({}), { s, page } = x; s.answer.sessionchat = J({ error: '이 이슈의 세션이 아니다' }, 400); await x.open(); await x.type('막 끝난 세션'); await x.hit(x.main);
    const e = await x.err(), n = s.gets.length;
  await sleep(650); await x.hit(x.main); await page.waitForSelector('.ss-list'); return { e, more: s.gets.length - n, after: await x.st(), x };
};
/* 실패 알림 치우기 — 창은 안 열리고, 머리 단추로 다시 열면 글이 그대로다 */
S.hushed = async () => {
  const x = await fresh({ phone: true }), { s, page } = x; let go; s.gate = new Promise((k) => { go = k; }); s.answer.sessionchat = J({}, 503);
  await x.open(); await x.type('치워도 남는 글'); await x.hit(x.main); await x.hit('.ss [data-a=close]'); go(); await x.toast(); await sleep(400);
  const box = await page.evaluate(() => [...document.querySelectorAll('.ss-toast,.ss-toast button')].map((e) => { const r = e.getBoundingClientRect(); return [r.left >= 0 && r.right <= innerWidth, r.height]; }));
  await x.hit('.ss-toast [data-a=hush]'); await sleep(400); const off = await page.evaluate(() => [document.querySelector('.ss-toast').classList.contains('on'), wdScreenSend.isOpen()]);
  await x.open(); return { box, off, text: (await x.st()).text, x };
};
/* 보내는 중 닫기 → 실패 → 알림의 「열기」 */
S.closed = async () => {
  const x = await fresh({}), { s, page } = x; let go; s.gate = new Promise((k) => { go = k; }); s.answer.sessionchat = J({}, 503); await x.open();
    await x.type('닫아도 된다'); await x.hit(x.main); const kb = await page.textContent('.ss-kb'); await x.hit('.ss [data-a=close]'); const mid = await x.st();
    await sleep(2200);         /* 손가락 시각(2초)이 아니라 보내는 중이라 미루나 */
  await page.evaluate(() => { window.__r = 0; wdFresh.refresh = () => { __r++; }; wdFresh.check('push', false, true); }); await sleep(300); const held = await page.evaluate(() => __r);
  go(); const toast = await x.toast(); await page.evaluate(() => wdScreenSend.isOpen()); await x.hit('.ss-toast button'); await x.ready(); return { kb, mid, held, toast, again: await x.st(), x };
};
S.keys = async () => {
  const x = await fresh({}), { page } = x; await page.evaluate(() => { window.__k = []; document.addEventListener('keydown', (e) => __k.push(e.key)); window.__r = 0;
    wdFresh.refresh = () => { __r++; }; });
  await x.open(); await x.type('남을 글'); await page.focus('.ss-cur'); for (const k of ['j', 'm', '/', 'n', 'Shift', 'Shift']) await page.keyboard.press(k);
  const r = await page.evaluate(() => [__k, !!document.querySelector('.markbar'), !!(window._sw && _sw.isOpen()), wdScreenSend.isOpen()]);
  await sleep(2200); await page.evaluate(() => wdFresh.check('push', false, true)); await sleep(100); const open = await page.evaluate(() => __r);
  await page.keyboard.press('Escape'); await sleep(2200); await page.evaluate(() => wdFresh.check('push', false, true)); await sleep(100);
    return { r, open, closed: await page.evaluate(() => __r), x };
};
S.mark = async () => {
  const x = await fresh({}), { page, s } = x; await page.evaluate(() => { window.__m = [];
    window.wdMark = { on: () => false, using: () => false, dropped: () => '', where: () => ({ path: '/issues#sel=issue-7', title: '이슈', iid: '7' }), set: (v) => __m.push([v, wdScreenSend.isOpen()]) }; });
  s.dests = { ...A.dests, here: { iid: 7, title: '지금 이슈', sid: 'sid-h', team: false } }; await x.open(); await x.type('마킹 갔다 온 글'); await x.hit('.ss [data-a=mark]');
    const m = await page.evaluate(() => __m); await x.open(); const back = await x.st();
  await x.hit('.ss-cur'); await x.hit('.ss-opt[data-k="here:7"]'); await x.hit(x.main); await x.toast(); return { m, back, get: s.gets.at(-1), post: s.posts[0], x };
};
/* 이슈의 정보 면 주소에는 표지(`#info`)를 붙인다 — 맨 주소는 산 세션이 있으면 대화 면으로 넘어간다(`talkview.INFO_GO_JS`) */
S.info = async () => {
  const x = await fresh({}), { page, s } = x, r = {};
  for (const u of ['/issues/7', '/issues/7/', '/issues/7?src=1', '/issues/7#idec', '/issues/7/talk', '/issues/7/talk#s-1', '/issues/8', '/issues?view=made#x']) { await page.goto('about:blank'); await page.goto(O + u); await page.waitForFunction(() => window.wdScreenSend); r[u] = await page.evaluate(() => wdMark.where().path); }
  await page.goto(O + '/issues/7'); await x.open(); await x.type('정보 면'); await x.hit(x.main); await x.toast(); const body = s.posts[0].f.text;
  await page.keyboard.press('m'); await page.click('#list .row >> nth=2'); await page.fill('.markbox textarea', '여기'); await page.keyboard.press('Control+Enter'); await sleep(300);
  return { r, body, mark: JSON.parse(s.posts[1].f.payload).path, x };
};
S.kbd = async () => {
  const x = await fresh({ phone: true, init: () => { const v = new EventTarget(); Object.assign(v, { height: 844, offsetTop: 0, scale: 1 });
    Object.defineProperty(window, 'visualViewport', { value: v }); } }), { page } = x; await x.open();
  await x.type(Array(12).fill('긴 글').join('\n')); await page.focus('.ss textarea'); await page.evaluate(() => { visualViewport.height = 480;
    visualViewport.dispatchEvent(new Event('resize')); }); await sleep(400);
  const r = await page.evaluate(() => ['.ss textarea', '.ss .ss-pri', '.ss-top'].map((q) => { const b = document.querySelector(q).getBoundingClientRect();
    return [b.top, b.bottom]; })); return { r, h: await page.evaluate(() => document.querySelector('.ss textarea').offsetHeight), x };
};
S.base = async () => { const x = await fresh({ url: '/c/x/issues?q=1', init: () => { window.WD_BASE = '/c/x'; } }), { s } = x; await x.open(); await x.type('접두');
    await x.hit(x.main); await x.toast(); await x.hit('.ss-toast button'); await x.page.waitForURL('**/talk'); return { get: s.gets[0], post: s.posts[0], url: x.page.url(), x }; };
/* 거르기 칸에 친 글이 주소에도 있다 — 창의 주소는 읽히고, 가렸다는 줄이 주소에는 있다고 말한다. 보내는 주소는 그대로다 */
S.addr = async () => {
  const q = '/issues?q=%EB%B9%84%EB%B0%80+%EB%82%B1%EB%A7%90&x=%3Cimg%20src%3Dx%20onerror%3Dwindow.__x%3D1%3E&bad=%E0%A4%A', x = await fresh({ url: q }), { page, s } = x; await x.open();
  const see = () => page.evaluate(() => [document.querySelector('.ss-url').textContent, document.querySelector('.ss-note').textContent, document.querySelectorAll('.ss-url *').length, window.__x || 0]);
  const on = await see(); await x.type('글'); await x.hit(x.main); await x.toast();
  await page.goto(O + '/issues?q=%EB%8B%A4%EB%A5%B8'); await x.open(); return { on, off: await see(), q, text: s.posts[0].f.text, x };
};
S.still = async () => { const x = await fresh({ ctx: { reducedMotion: 'reduce' } }), { page } = x; await x.open();
    const t = await page.evaluate(() => getComputedStyle(document.querySelector('.ss-box')).transitionProperty + getComputedStyle(document.querySelector('.ss-box')).transitionDuration); await page.keyboard.press('Escape'); await sleep(30); return { t, gone: await page.evaluate(() => document.querySelector('.ss').hidden), x }; };
/* 찍는 도중 누른 단추와 목록이 새로 그려져 사라진다 */
S.redraw = async () => { const x = await fresh({}), { page } = x; await page.evaluate(() => { const b = document.createElement('button');
    b.innerHTML = '<span class="msr">add</span>'; document.body.append(b); wdScreenSend.open(b); b.remove(); document.querySelector('#list').innerHTML = '';
    wdFresh.refresh = () => { window.__r = 1; }; wdFresh.check('push', false, true); }); await x.ready(); const o = await x.st(); await page.keyboard.press('Escape');
    return { o, r: await page.evaluate(() => window.__r || 0), x }; };

"""

TAIL_JS = r"""
for (const n of Object.keys(S)) {
  if (process.argv[3] !== n) continue;
  try { const r = await S[n](); const { x } = r; delete r.x; r.errs = x.s.errs; await x.ctx.close(); out[n] = r; } catch (e) { out[n] = { error: String(e.stack || e) }; }
}
await b.close();
console.log(JSON.stringify(out));
"""

_BODY = """<nav class="faces" data-iid="7" data-live="1"></nav><div class="card"><input type="text" value="비밀 낱말"><div class="rows" id="list">""" + "".join(
    f'<a class="row" href="/issues/{n}"><span class="row-name">#{n} 화면을 고치는 일</span></a>' for n in range(1, 9)) + "</div></div>"


def write_payload(d, monkeypatch, page=None, scenes=_SCENES, slot=None):
    """브라우저 장면의 재료 — 실제 셸 쪽 한 장(`page()` 가 그린다), 그 쪽이 부르는 자산, 흉내 낼 답. `slot()` 은 칸 문서 {경로: 글}(`*` 는 그 밖)."""
    monkeypatch.setattr(ui, "_page_token", lambda: "tok-1")
    html = page() if page else ui.page("이슈", _BODY, active="/issues", chrome=True)
    files, slots = {}, slot() if slot else None
    for u in re.findall(r'/assets/([^"?)]+)', "".join([html, *(slots or {}).values()])):
        a = ui.shell_asset(u)
        if a:
            files[u] = [base64.b64encode(a[0]).decode(), a[1]]
    (d / "p.json").write_text(json.dumps({"html": html, "files": files, "dir": ASSETS, "dests": _dests(), "mate": _mate(), "sec": _sec(), "xss": XSS, "slot": slots}), encoding="utf-8")
    js = d / "ss.mjs"
    js.write_text((HEAD_JS + scenes + TAIL_JS).replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    return js


@pytest.fixture(scope="module")
def harness(tmp_path_factory):
    d = tmp_path_factory.mktemp("ss")
    with pytest.MonkeyPatch.context() as mp:
        return write_payload(d, mp), d / "p.json"


def run_scene(harness):
    """장면 하나를 돌린 결과 — 시험마다 제 장면만 돈다(한 번에 다 돌리면 나눠 도는 게이트의 일꾼마다 전부를 되풀이한다)."""
    def get(name):
        p = subprocess.run(["node", *map(str, harness), name], capture_output=True, text=True, timeout=120)
        assert p.returncode == 0, p.stderr
        r = json.loads(p.stdout.strip().splitlines()[-1])[name]
        assert "error" not in r, r["error"]
        assert r["errs"] == []
        return r
    return get


@pytest.fixture
def scene(harness):
    return run_scene(harness)


@needs_browser
def test_a_message_held_behind_a_stopped_turn_is_not_called_sent(scene):
    r = scene("afterturn")
    assert r["toast"] == ["#2393 하던 일이 끝나면 보낸다", "그림과 화면 주소를 함께 보낸다", "대화 열기"]
    assert r["cls"] == "ss-toast on ss-wait"


@needs_browser
def test_send_to_field_posts_once_with_image_and_text(scene):
    r = scene("field")
    assert r["first"]["open"] and r["first"]["main"] == "#2393 세션에 보내기" and r["first"]["focus"] == "TEXTAREA"
    assert r["first"]["note"].startswith("입력칸 1곳의 값은 가렸다.") and r["pic"] == [1280, 900]
    assert (r["sending"]["busy"], r["sending"]["lock"], r["sending"]["off"], r["sending"]["main"]) == (True, True, True, "보내는 중")
    assert len(r["posts"]) == 1                                       # 잇단 두 누름, Ctrl+Enter 두 번, 600ms 뒤 한 번 더
    p = r["posts"][0]
    assert (p["path"], p["accept"]) == ("/issues/2393/sessionchat", "application/json")
    assert (p["f"]["token"], p["f"]["sid"]) == ("tok-1", "sid-a")
    assert p["f"]["text"] == ("[화면 보내기] 목록이 안 보인다\n\n화면: /issues?view=made (이슈) · 1280×900\n자리: (화면 전체)\n"
                              "그림에서 입력칸 1곳의 값을 가렸다")
    img = p["f"]["img"]
    assert re.fullmatch(r"screen-\d{8}-\d{6}\.jpg", img["name"]) and img["type"] == "image/jpeg" and img["head"] == "ffd8ff" and img["size"] > 5000
    assert r["toast"] == ["#2393 세션에 보냈다", "그림과 화면 주소를 함께 보냈다", "대화 열기"]
    # 하던 화면 그대로이고 초점은 누른 단추로, 쓰던 글과 그림은 비운다
    assert r["navs"] == ["/issues?view=made"] and not r["after"]["open"] and "topsend" in r["after"]["focus"]
    assert r["draft"] is None and r["urls"] == 0 and r["hold"]
    assert r["gets"] == ["/screensend/dests"]


@needs_browser
def test_secretary_is_the_first_row_with_its_own_icon(scene):
    r = scene("sec")
    assert (r["first"]["cur"], r["first"]["main"]) == ("조수", "조수에게 보내기")
    assert r["opts"] == ["조수", "기술지원", "관제소2 #2393", "설치지원 #2431", "따로 시작", "새 이슈"]
    assert r["ic"] == "room_service" and r["cur"] == "room_service"


@needs_browser
def test_empty_text_sends_nothing(scene):
    r = scene("empty")
    assert r["posts"] == 0 and r["e"]["err"] == "요청이 비었다" and r["e"]["focus"] == "TEXTAREA" and r["e"]["open"]
    assert r["cleared"] is None


@needs_browser
@pytest.mark.parametrize("name,w,h", [("new", 1280, 900), ("new390", 390, 844)])
def test_new_issue_posts_launch_and_repo_and_toast_has_number(scene, name, w, h):
    r = scene(name)
    assert r["opts"] == ["기술지원", "관제소2 #2393", "설치지원 #2431", "따로 시작", "새 이슈"]
    assert r["picked"]["main"] == "담고 세션 시작" and r["plan"] == ["첫 줄 제목", "console", "opus · high"]
    (p,) = r["posts"]
    assert p["path"] == "/issues/new"
    assert {k: p["f"][k] for k in ("token", "fmt", "to", "launch", "repo")} == {"token": "tok-1", "fmt": "json", "to": "new", "launch": "1", "repo": "console"}
    assert p["f"]["text"].startswith(f"첫 줄 제목\n둘째 줄\n\n화면: /issues?view=made (이슈) · {w}×{h}\n")
    assert p["f"]["files"]["head"] == "ffd8ff"
    assert r["toast"] == ["#20112 를 만들고 띄웠다", "첫 줄 제목", "대화 열기"] and r["path"] == ["/issues", None]


@needs_browser
@pytest.mark.parametrize("name", ["newwait", "newwait390"])
def test_new_issue_waiting_for_a_slot_is_not_a_failure(scene, name):
    """API 자리가 없어 줄에 섰다(이슈 #20731) — 못 띄웠다고도, 띄웠다고도 하지 않는다. 폰에서도 한 알림에 든다."""
    r = scene(name)
    assert r["toast"] == ["#20112 를 만들었다", "API 자리가 나면 세션을 띄운다.", "이슈 열기"] and r["fit"] and r["posts"] == 1


@needs_browser
@pytest.mark.parametrize("name,low", [("newoff", 32), ("newoff390", 44)])
def test_new_issue_can_be_registered_without_a_session(scene, name, low):
    """등록만 하기(이슈 #20485) — 체크는 새 이슈에만 서고 늘 켜진 채 열린다. 끄면 `launch` 를 안 싣고, 그림을 못 올렸을 때도 세션을 안 띄운다."""
    r = scene(name)
    assert r["before"] is False, "새 이슈가 아닌 보낼 곳에는 안 선다"
    assert r["on"][:3] == ["checkbox", "true", r["on"][2]] and r["on"][2].endswith("세션 바로 띄우기") and r["on"][3] >= low
    assert (r["mainOn"], r["off"][1], r["mainOff"], r["again"][1]) == ("담고 세션 시작", "false", "담기만", "true")
    assert r["held"] == "start", "누른 뒤 초점이 그 자리에 남는다"
    assert r["plan"] == ["첫 줄 제목", "console", "띄우지 않는다. 이슈에서 띄운다"]
    assert r["retry"] == "그림 올리기" and r["locked"] is True
    assert [p["path"] for p in r["posts"]] == ["/issues/new", "/issues/20112/file"], "세션 띄우기(`/session`)를 안 부른다"
    f = r["posts"][0]["f"]
    assert ("launch" in f, f["repo"], f["to"]) == (False, "console", "new")
    assert r["toast"] == ["#20112 를 만들었다", "세션은 띄우지 않았다. 이슈에서 띄운다.", "이슈 열기"]


@needs_browser
def test_new_issue_without_own_repo_is_made_undecided_and_not_launched(scene):
    """관제소 저장소를 모르면 새 이슈는 「안 정함」이다 — 사람 앞 띄우기는 발사 자리가 거절하므로(이슈 #20179 판 2) 창은 띄운다고 하지
    않고 만들기만 한다. `launch`·`repo` 칸을 안 싣는다."""
    r = scene("newbare")
    assert r["picked"]["main"] == "담기만"
    assert r["plan"] == ["첫 줄 제목", "안 정함 — 띄우기 전에 저장소를 고른다", "띄우지 않는다. 이슈에서 저장소를 고른 뒤 띄운다"]
    (p,) = r["posts"]
    assert p["path"] == "/issues/new" and (p["f"]["to"], "launch" in p["f"], "repo" in p["f"]) == ("new", False, False)
    assert r["toast"] == ["#20112 를 만들었다", "저장소를 안 정했다. 이슈에서 저장소를 고른 뒤 띄운다.", "이슈 열기"]


@needs_browser
def test_relay_failure_offers_talk_and_resend_uses_mid(scene):
    r = scene("relay")
    assert (r["e"]["err"], r["e"]["main"], r["e"]["side"], r["e"]["lock"]) == ("#2393 세션이 아직 읽지 못한다", "대화 열기", "다시 보내기", True)
    assert r["draft"] is None and r["e"]["text"] == "세션이 바뀐다"
    assert r["e2"]["lock"] and r["e2"]["main"] == "다시 보내기"           # 이어 보내기가 503 이어도 새로 보내지 않는다
    assert r["posts"] == [["/issues/2393/sessionchat", "sid-a", None], ["/issues/2393/sessionchat/resend", "sid-new", "m-7"],
                          ["/issues/2393/sessionchat/resend", "sid-new", "m-7"]]
    assert r["toast"] == ["#2393 세션을 깨우는 중", "깨면 글과 그림을 읽는다. 못 깨우면 대화에 표시된다.", "대화 열기"]


@needs_browser
def test_late_resend_is_not_called_sent(scene):
    r = scene("resent")
    assert r["e"]["why"] == "답을 받기 전에 연결이 끊겼다. 다시 눌러도 같은 글이 두 번 가지 않는다."
    assert r["toast"] == ["이미 다시 보냈다", "대화에서 확인한다", "대화 열기"] and not r["after"]["open"]


@needs_browser
def test_closing_a_stored_failure_clears_the_text(scene):
    r = scene("relayclose")
    assert r["stay"] == 1                                             # 처음 연 쪽 하나뿐 — 둘째 누름이 대화로 옮기지 않았다
    assert r["again"]["text"] == "" and r["again"]["err"] is None and not r["again"]["lock"]


@needs_browser
def test_lost_answer_keeps_text_and_does_not_resend(scene):
    r = scene("lost")
    assert (r["e"]["err"], r["e"]["main"], r["e"]["side"]) == ("보내졌는지 모른다", "대화에서 확인", "다시 보내기")
    assert r["n"] == r["n2"] == 1 and r["e"]["text"] == "답이 끊긴다" and not r["e"]["lock"] and r["e"]["pic"]
    assert json.loads(r["draft"])["text"] == r["again"]["text"] == "답이 끊긴다"


@needs_browser
def test_launch_failure_retries_session_not_issue(scene):
    r = scene("launch")
    assert (r["e"]["err"], r["e"]["main"], r["e"]["side"], r["e"]["lock"]) == ("#20112 를 만들었지만 세션을 못 띄웠다", "세션 다시 띄우기", "이슈 열기", True)
    assert r["e2"]["why"] == "글과 그림은 그 이슈에 담겼다. 다시 눌러도 이슈를 또 만들지 않는다. 까닭: " + XSS and r["draft"] is None
    assert (r["e3"]["err"], r["e3"]["main"], r["e3"]["lock"]) == ("보내졌는지 모른다", "이슈에서 확인", True)
    assert r["posts"] == ["/issues/new"] + ["/issues/20112/session"] * 3 and r["sess"] == {"token": "tok-1", "fmt": "json"}
    assert r["toast"][0] == "#20112 를 만들고 띄웠다"


@needs_browser
def test_upload_failure_uploads_then_launches(scene):
    r = scene("upload")
    assert r["e"]["main"] == r["e2"]["main"] == "그림 올리고 띄우기" and r["e2"]["lock"]
    assert [r[k]["why"].split(" 까닭: ")[1] for k in ("e", "e2", "e3")] == ["b", "0 바이트 파일이다", "첨부를 저장하지 못했다"]
    assert r["e3"]["main"] == "그림 올리고 띄우기" and r["e3"]["lock"]
    assert r["posts"] == ["/issues/new"] + ["/issues/20112/file"] * 3 + ["/issues/20112/session"] and r["file"]["head"] == "ffd8ff" and r["once"] == "1"
    assert r["toast"][0] == "#20112 를 만들고 띄웠다"


@needs_browser
def test_bake_timeout_opens_window_without_picture(scene):
    r = scene("timeout")
    assert r["spin"] == ["progress_activity", "true", True, 1] and not r["before"]["open"]        # 두 번 눌러도 한 번 찍는다
    assert r["at5"]["open"] and (r["at5"]["cap"], r["at5"]["main"], r["at5"]["pic"]) == ("화면을 찍지 못했다", "그림 없이 보내기", False)
    assert r["back"] == ["screenshot_monitor", False]
    late, urls = r["late"]
    assert not late["pic"] and urls == 0                              # 늦게 온 그림은 버리고 주소도 푼다
    assert (r["again"]["pic"], r["again"]["cap"], r["again"]["text"], r["again"]["cur"]) == (True, None, "못 찍었다", "설치지원 #2431")
    assert r["failed"]["cap"] == "화면을 찍지 못했다"
    (p,) = r["posts"]
    assert p["f"]["text"].endswith("\n그림 없음(찍지 못했다)") and "img" not in p["f"]


@needs_browser
def test_draft_survives_reload_and_clears_after_send(scene):
    r = scene("draft")
    assert (r["kept"]["text"], r["kept"]["cur"]) == ("쓰던 글", "설치지원 #2431")
    # 지금 보는 이슈는 창을 닫았다 열면 남고, 새로 실은 화면에서는 기본값이다
    assert r["here"] == "#7 세션" and r["moved"] == "관제소2 #2393"
    assert r["gone"] is None and r["blank"]["text"] == "" and set(r["gets"]) == {"/screensend/dests?iid=7"}


@needs_browser
def test_draft_is_kept_on_the_device(scene):
    """쓰던 글은 기기에 남는다(이슈 #20683) — 탭 저장소가 빈 새 창에도 서고, 옛 탭 초안은 한 번 옮겨 오고, 14일 지난 것은 버리고, 보낸 글은
    다른 창에서도 빈다."""
    r = scene("window")
    assert r["other"] == "창을 바꿔도 남는 글"
    assert r["old"] == ["옛 탭 초안", None, True] and r["stale"] == ""
    assert r["same"] == "저쪽에서 보낼 글" and r["gone"] == ""
    assert r["mine"] == "이쪽에서 쓰는 글" and r["later"] == ["저쪽에서 쓰는 글"] * 3
    assert r["sent"] == ["이 창의 글", None] and r["unsent"] == ["이 창의 글"] * 2


@needs_browser
def test_revived_page_follows_the_stored_draft(scene):
    r = scene("revived")
    assert r["added"] == ["첫 문장. 덧붙인 문장", "설치지원 #2431"] and r["kept"] == "첫 문장. 덧붙인 문장!"
    assert r["n"] == 1 and r["gone"] == ["", "관제소2 #2393"] and r["n2"] == 1               # 다른 화면에서 보낸 글은 되살아나지 않는다
    assert r["talk"] == "답이 끊긴 글" and r["n3"] == 3
    assert r["open"] == [True, "", 0] and r["n4"] == 3                                    # 연 채 되살아난 창도 같다


@needs_browser
@pytest.mark.parametrize("how", ["setItem", "all"])
def test_text_stays_on_the_page_without_storage(scene, how):
    r = scene("nostore" + how)
    assert (r["again"]["text"], r["again"]["cur"]) == ("저장 못 하는 글", "설치지원 #2431")
    assert (r["after"]["text"], r["after"]["cur"]) == ("", "관제소2 #2393")


@needs_browser
def test_expired_login_says_reload_not_maybe_sent(scene):
    r = scene("login")
    assert (r["e"]["err"], r["e"]["why"], r["e"]["main"], r["e"]["side"]) == ("화면이 낡았다", "화면을 새로고침한 뒤 다시 보낸다. 글은 남는다.", "새로고침", None)
    assert json.loads(r["draft"])["text"] == "로그인이 풀렸다" and r["toast"][0] == "#2393 세션에 보냈다"


@needs_browser
def test_back_button_closes_viewer_list_window_in_order(scene):
    r = scene("back")
    assert r["focus"] == "ss-box"                                     # 폰은 글 칸에 초점을 안 준다
    assert r["r"] == [[True, True, True], [False, True, True], [False, False, True], [False, False, False]]
    assert r["n"] == 2 and r["url"].endswith("second=1") and r["st"] is None
    assert r["sheet"] == [False, True] and r["sheet2"] is False
    assert r["reloaded"] is None and r["prev"].endswith("view=made")


@needs_browser
def test_escape_order_and_focus_stays_inside(scene):
    r = scene("escape")
    assert [x[:3] for x in r["r"]] == [[True, True, True], [False, True, True], [False, False, True], [False, False, False]]
    assert r["r"][1][3] == "ss-zoom" and r["r"][2][3] == "ss-cur" and "topsend" in r["r"][3][3]
    assert all(r["seen"]) and r["state"] is None                      # 데스크톱은 기록 칸을 안 쌓는다


def test_feel_values_and_drag_close_come_from_the_shared_module():
    """손맛 값(찍기 시한·알림 10초·진동·둘째 누름 막이·닫기 문턱·튕김)은 공용 손맛 모듈 `esqFeel.K` 한 곳이다(이슈 #20186). 끌어 닫기는
    창 머리를 누를 때 `esqFeel.drag` 를 묶고(손짓 끝에 푼다) 놓는 순간의 속도로 가른다 — 누른 때부터의 평균(`timeStamp` 차)이 아니다.
    닫힘·제자리는 스프링(`follow(창,'y').to`)이고, 닫힘은 스프링이 끝까지 내려온 뒤에만 숨긴다."""
    js = ui.SCREENSEND_JS
    for s in ("K().shot", "K().undo", "K().again", "h * k.close", "v >= k.flingV && off >= k.flingMin", "esqFeel.buzz(",
              "esqFeel.drag(", "axis: 'y'", "min: 0", "esqFeel.follow(box, 'y')"):
        assert s in js, s
    assert "FEEL" not in js and "vibrate" not in js and "e.timeStamp - m.t" not in js


@needs_browser
def test_drag_40_stays_300_closes(scene):
    r = scene("drag")
    assert r["p40"] == [True, ""] and r["slow80"] == [True, ""]
    assert r["fling80"][0] is False and r["p300"][0] is False
    assert r["mid"] == [True, True] and r["end"] == [False, ""]


@needs_browser
def test_team_destination_says_everyone_can_see(scene):
    r, say = scene("team"), "이 그림은 팀원 모두가 볼 수 있다"
    assert say not in r["mine"] and say in r["team"] and say in r["head"] and r["same"]
    assert say in r["neu"] and say in r["neuHead"]
    assert not r["dropped"]["pic"] and not r["dropped"]["view"] and r["dropped"]["open"]
    assert r["body"]["text"].endswith("\n그림 없음(사람이 뺐다)") and "img" not in r["body"]


@needs_browser
@pytest.mark.parametrize("name,w,h", [("keeper", 1280, 900), ("keeper390", 390, 844)])
def test_member_window_sends_to_the_keeper(scene, name, w, h):
    r, say = scene(name), "이 그림은 팀원 모두가 볼 수 있다"
    assert (r["first"]["cur"], r["first"]["main"], r["first"]["off"]) == ("관제소 담당자 bob", "담당자에게 보내기", False)
    assert say in r["first"]["note"] and say in r["head"]                # 판단 45 — 그림 옆, 크게 보기, 보낼 곳 아래
    assert r["plan"] == ["제목", "팀원의 요청", "보는 사람", "팀원 모두(글과 그림). 보낸 뒤에는 지울 수 없다", "그다음", "담당자가 알림을 받고 시작한다. 진행은 이 이슈에서 본다"]
    assert r["opts"] == ["관제소 개선", "관제소 담당자 bob", "내 기술지원 세션", "관제소2 #2393", "설치지원 #2431", "따로 시작", "새 이슈"] and r["ic"] == "group"
    (p,) = r["posts"]                                                    # 잇단 두 누름, Ctrl+Enter 두 번, 600ms 뒤 한 번 더
    assert p["path"] == "/issues/new" and set(p["f"]) == {"token", "fmt", "to", "text", "files"} and (p["f"]["to"], p["f"]["fmt"]) == ("keeper", "json")
    assert p["f"]["text"] == (f"팀원의 요청\n둘째 줄\n\n화면: /issues?view=made (이슈) · {w}×{h}\n자리: (화면 전체)\n그림에서 입력칸 1곳의 값을 가렸다\n"
                              f"그림: {p['f']['files']['name']}")
    assert p["f"]["files"]["head"] == "ffd8ff" and re.fullmatch(r"screen-\d{8}-\d{6}\.jpg", p["f"]["files"]["name"])
    assert r["toast"] == ["#150 로 담당자에게 보냈다", "bob 에게 알림이 간다. 진행은 이 이슈에서 본다.", "이슈 열기"] and r["draft"] is None and r["path"] == "/issues"


@needs_browser
def test_unsent_request_and_late_picture_are_not_called_sent(scene):
    r = scene("keeperlate")
    wait = ["ss-toast on ss-wait", "schedule"]
    assert r["r"] == [[["아직 보내지 못했다", "팀 서버에 닿지 않는다. 내 콘솔에 담아 두었고, 닿으면 저절로 간다.", "이슈 열기"], wait, None],
                      [["아직 보내지 못했다", XSS, "이슈 열기"], wait, None],        # 먼저 고칠 것이 있으면 그것을 말한다
                      [["#150 로 글만 보냈다", "그림은 아직 못 올렸다. 팀 서버에 닿으면 저절로 붙는다.", "이슈 열기"], wait, None]] and r["n"] == 3


@needs_browser
def test_refused_request_locks_and_never_resends_or_launches(scene):
    r = scene("keeperno")
    assert (r["e"]["err"], r["e"]["main"], r["e"]["side"], r["e"]["lock"]) == ("담당자에게 가지 않았다", "이슈 열기", None, True)
    assert r["e"]["why"].endswith(" 까닭: " + XSS) and r["imgs"] == [0, 0] and r["draft"] is None and r["n"] == 1
    assert r["plan"] == 0                                                # 「담당자가 알림을 받고 시작한다」가 남아 있지 않다
    assert r["again"]["text"] == "" and r["again"]["err"] is None and r["posts"] == ["/issues/new"] * 2


@needs_browser
def test_lost_answer_to_the_keeper_is_checked_not_resent(scene):
    r = scene("keeperlost")
    assert (r["e"]["err"], r["e"]["main"], r["e"]["side"], r["e"]["lock"]) == ("보내졌는지 모른다", "이슈 목록에서 확인", "다시 보내기", False)
    assert r["n"] == r["n2"] == 1 and r["e"]["text"] == "답이 끊긴다" and r["e"]["pic"]
    assert (r["e2"]["err"], r["e2"]["main"]) == ("보내졌는지 모른다", "이슈 목록에서 확인") and json.loads(r["draft"])["text"] == "답이 끊긴다"
    assert r["posts"] == [["/issues/new", "keeper"]] * 2 and r["same"]   # 사람이 누른 다시 보내기 하나 — 같은 그림 이름이라 서버가 겹친 그림을 알아본다


@needs_browser
def test_keeper_request_without_a_picture_says_so(scene):
    r = scene("keepernopic")
    assert r["plan"][1] == "팀원 모두(글). 보낸 뒤에는 지울 수 없다"
    assert r["f"]["text"].endswith("\n그림 없음(사람이 뺐다)") and "files" not in r["f"]


@needs_browser
def test_a_failure_notice_can_be_put_away(scene):
    r = scene("hushed")
    assert all(b[0] for b in r["box"]) and [b[1] for b in r["box"][1:]] == [44, 44]      # 화면 안, 손가락 크기
    assert r["off"] == [False, False] and r["text"] == "치워도 남는 글"


@needs_browser
def test_mark_memo_tells_a_member_where_marks_stay(scene):
    assert scene("markboxtrue")["t"] == "담은 마크는 내 인박스에만 남는다. 담당자에게는 「화면 보내기」로 보낸다."
    assert scene("markboxfalse")["t"] is None


@needs_browser
def test_user_text_is_never_html(scene):
    r = scene("xss")
    assert r["hit"] == 0 and r["imgs"] == 1 and r["timgs"] == 0       # 창의 그림은 찍은 것 하나뿐
    assert sum(XSS in t for t in r["shown"]) == 5 and r["why"] == XSS and r["toast"][1] == XSS


@needs_browser
def test_typing_goes_on_while_the_list_arrives(scene):
    r = scene("slow")
    assert (r["wait"]["cur"], r["wait"]["main"], r["wait"]["off"]) == ("보낼 곳을 찾는 중", "보내기", True)
    assert r["came"]["text"] == "쓰는 중" and not r["came"]["off"] and r["same"] == [True, 1]


@needs_browser
def test_no_default_waits_for_a_choice(scene):
    r = scene("nodefault")
    for k in ("first", "again"):
        assert (r[k]["cur"], r[k]["main"], r[k]["off"], r[k]["text"]) == ("보낼 곳을 고른다", "보내기", True, "어디로 보낼까")
    assert r["n"] == 0 and r["picked"]["main"] == "#2431 세션에 보내기" and not r["picked"]["off"] and r["to"] == "/issues/2431/sessionchat"


@needs_browser
def test_list_failure_asks_before_sending(scene):
    r = scene("listfail")
    assert (r["bad"]["cur"], r["bad"]["list"], r["bad"]["off"]) == ("기술지원 목록을 못 읽었다", True, True)
    assert (r["good"]["cur"], r["good"]["off"]) == ("관제소2 #2393", False)
    assert r["neu"]["main"] == "담고 세션 시작" and r["plan"] == ["목록 없이", "목록을 못 읽어 모른다 — 관제소가 정한다"]   # 서버가 등록 기본 태그로 정한다
    maybe = "팀 이슈가 되면 이 그림은 팀원 모두가 볼 수 있다"
    assert maybe not in r["bad"]["note"] and maybe in r["neu"]["note"] and maybe in r["head"]      # 목록을 못 읽어 팀 이슈가 될지 모른다
    assert maybe not in r["nopic"]["note"]
    assert "repo" not in r["sent"] and "launch" in r["sent"]


@needs_browser
def test_ended_session_says_why_and_reads_the_list_again(scene):
    r = scene("stale")
    assert (r["e"]["err"], r["e"]["why"], r["e"]["main"], r["e"]["text"]) == ("보내지 못했다", "이 이슈의 세션이 아니다", "다른 곳 고르기", "막 끝난 세션")
    assert r["more"] == 1 and r["after"]["list"] and r["after"]["err"] is None and r["after"]["text"] == "막 끝난 세션"


@needs_browser
def test_failure_after_closing_is_told_and_reopens_as_it_was(scene):
    r = scene("closed")
    assert r["kb"] == "창은 닫아도 된다. 다른 화면으로 옮기면 끊길 수 있다." and not r["mid"]["open"] and r["mid"]["busy"]
    assert r["held"] == 0                                             # 보내는 동안 쪽이 스스로 다시 받지 않는다
    assert r["toast"] == ["보내지 못했다", "글은 남아 있다", "열기", "close"]
    assert (r["again"]["err"], r["again"]["text"], r["again"]["pic"]) == ("보내지 못했다", "닫아도 된다", True)


@needs_browser
def test_page_keys_and_refresh_wait_while_open(scene):
    r = scene("keys")
    assert r["r"] == [[], False, False, True]
    assert r["open"] == 0 and r["closed"] == 1                        # 닫은 뒤 남은 글이 쪽을 바쁨으로 굳히지 않는다


@needs_browser
def test_mark_choice_folds_the_window_and_keeps_the_draft(scene):
    r = scene("mark")
    assert r["m"] == [[True, False]] and r["back"]["text"] == "마킹 갔다 온 글"
    assert r["get"].endswith("?iid=7") and r["post"]["path"] == "/issues/7/sessionchat" and r["post"]["f"]["sid"] == "sid-h"
    assert "화면: /issues#sel=issue-7 (이슈) · " in r["post"]["f"]["text"]


@needs_browser
def test_info_surface_address_opens_the_info_surface(scene):
    r = scene("info")
    assert r["r"] == {"/issues/7": "/issues/7#info", "/issues/7/": "/issues/7/#info", "/issues/7?src=1": "/issues/7?src=1#info", "/issues/7#idec": "/issues/7#info",
                      "/issues/7/talk": "/issues/7/talk", "/issues/7/talk#s-1": "/issues/7/talk", "/issues/8": "/issues/8",      # 시험 쪽의 면 전환은 7번 것이다
                      "/issues?view=made#x": "/issues?view=made"}
    assert "\n화면: /issues/7#info (이슈) · " in r["body"] and r["mark"] == "/issues/7#info"
    import talkview
    assert talkview.INFO_MARK == "#info" and '<nav class="faces" data-iid="7"' in talkview.faces_nav(7, [], {}, current="info")


@needs_browser
def test_phone_keyboard_leaves_text_and_button_visible(scene):
    r = scene("kbd")
    (text, main, top), h = r["r"], r["h"]
    assert h == 210 and main[1] <= 480 and top[0] >= 0                # 여덟 줄까지 자란다
    assert text[1] <= main[0] and text[0] >= top[1] - 1


@needs_browser
def test_masked_value_in_the_address_is_said(scene):
    r = scene("addr")
    url, note, kids, ran = r["on"]
    assert url == "/issues?q=비밀 낱말&x=<img src=x onerror=window.__x=1>&bad=%E0%A4%A" and (kids, ran) == (0, 0)
    assert note.startswith("입력칸 1곳의 값은 가렸다. 주소에는 그 값이 있다. 필요한 값은 요청에 적는다.")
    assert r["off"][0] == "/issues?q=다른" and "주소에는" not in r["off"][1]
    assert f"\n화면: {r['q']} (이슈)" in r["text"]


@needs_browser
def test_base_path_is_added_to_calls_and_left_out_of_the_text(scene):
    r = scene("base")
    assert r["get"] == "/c/x/screensend/dests" and r["post"]["path"] == "/c/x/issues/2393/sessionchat"
    assert "화면: /issues?q=1 (이슈)" in r["post"]["f"]["text"] and r["url"].endswith("/c/x/issues/2393/talk")


@needs_browser
def test_reduced_motion_has_no_transition(scene):
    r = scene("still")
    assert r["t"] in ("none0s", "all0s") and r["gone"]


@needs_browser
def test_redraw_while_shooting_still_opens(scene):
    r = scene("redraw")
    assert r["o"]["open"] and r["o"]["pic"] and r["r"] == 0


# ── 스스로 새로 고치는 화면(`ui.page(refresh=)`) ──────────────────────────────

_REFRESH_SCENES = r"""
S.refresh = async () => {
  const x = await fresh({ url: '/relay' }), { page, s } = x, n = () => s.navs.length, wait = async (k) => { for (let i = 0; i < 60 && n() < k; i++) await sleep(100); return n(); }, r = {};
  r.idle = await wait(2); await page.waitForLoadState(); await page.waitForFunction(() => window.wdScreenSend);
  await x.open(); await x.type('쓰는 중'); const at = n(); await sleep(3500); r.open = [n() - at, (await x.st()).open, (await x.st()).text];
  /* 닫은 채 보내는 중 → 못 보냈다는 알림이 선 동안 → 걷힌 뒤 */
  let go; s.gate = new Promise((k) => { go = k; }); s.answer.sessionchat = J({}, 503); await x.hit(x.main); await x.hit('.ss [data-a=close]'); await sleep(3000);
    r.sending = n() - at; go(); await x.toast(); await sleep(3000); r.told = n() - at;
  await x.hit('.ss-toast button'); await x.ready(); await x.hit('.ss [data-a=close]'); r.after = await wait(at + 1) - at; return { ...r, x };
};
S.slowreload = async () => {   /* 다시 받는 답이 간격보다 느리다 — 끊고 또 청하지 않는다 */
  const x = await fresh({ url: '/relay' }), { page, s } = x; await page.evaluate(() => { window.__old = 1; });
  s.nav = (p, n) => (n === 2 ? { wait: 4000 } : null);
  let fresh2 = false; for (let i = 0; i < 90 && !fresh2; i++) { await sleep(100); fresh2 = await page.evaluate(() => !window.__old).catch(() => false); }
  return { navs: s.navs.length, fresh2, x };
};
S.link = async () => {   /* 누른 링크의 답이 간격보다 느리다 — 타이머가 그 이동을 끊지 않는다 */
  const x = await fresh({ url: '/relay' }), { page, s } = x;
  await page.evaluate(() => { document.body.insertAdjacentHTML('beforeend', '<a id="lk" href="/relay?go=1">x</a>'); });
  s.nav = (p) => (p.includes('go=1') ? { wait: 5000 } : null);
  await page.click('#lk', { noWaitAfter: true });
  for (let i = 0; i < 90 && !page.url().includes('go=1'); i++) await sleep(100);
  return { url: page.url(), navs: s.navs.slice(), x };
};
const DL = { status: 200, headers: { 'content-disposition': 'attachment; filename=a.zip' }, contentType: 'application/zip', body: 'zz' };
const dlSetup = async (x) => {
  await x.page.evaluate(() => { document.body.insertAdjacentHTML('beforeend', '<a id="dl" href="/relay/a.zip">x</a>');
    const st = window.setTimeout, ct = window.clearTimeout; window.__live = new Map();
    window.setTimeout = (f, ms, ...a) => { const id = st((...b) => { __live.delete(id); return f(...b); }, ms, ...a); __live.set(id, ms); return id; };
    window.clearTimeout = (id) => { __live.delete(id); return ct(id); }; });
  x.s.nav = (p) => (p.endsWith('a.zip') ? { fulfill: DL } : null);
  await x.page.click('#dl', { noWaitAfter: true }); for (let i = 0; i < 30 && x.s.navs.length < 2; i++) await sleep(100); await sleep(300);
};
const reloads = async (x, k) => { for (let i = 0; i < 20 && x.s.navs.length < k; i++) await sleep(100); await sleep(300); return x.s.navs.length; };
S.resume = async () => {   /* 내려받기·취소로 이 문서에 머문 이동 — 새로 고침이 영영 죽지 않고, 한 번 건넌 뒤 되살아난다 */
  const x = await fresh({ url: '/relay', clock: true, every: 30 }), { page } = x, r = {}; await dlSetup(x); r.dl = x.s.navs.length;
  await page.clock.runFor(40000); r.at40 = await reloads(x, 3);
  await page.clock.runFor(25000); r.at65 = await reloads(x, 3); return { ...r, x };
};
S.bfcache = async () => {   /* 되살아날 때 다시 거는 타이머는 하나뿐이다 */
  const x = await fresh({ url: '/relay', clock: true, every: 30 }), { page } = x, r = {}; await dlSetup(x);
  r.armed = await page.evaluate(() => [...__live.values()].filter((m) => m >= 30000));   /* 다른 짧은 타이머(재는 줄 등)는 안 센다 */
  r.twice = await page.evaluate(() => { for (let i = 0; i < 2; i++) { const e = new Event('pageshow'); e.persisted = true; window.dispatchEvent(e);
    } return [...__live.values()].filter((m) => m === 30000).length; });
  return { ...r, x };
};
S.noscript = async () => { const x = await fresh({ url: '/relay', ctx: { javaScriptEnabled: false } }); for (let i = 0; i < 60 && x.s.navs.length < 2;
    i++) await sleep(100); return { n: x.s.navs.length, x }; };
/* 알림 판은 스스로 새로 고치는 화면에 안 덮고(답하는 중에 판이 사라진다), 파일 화면의 조각 받기는 「스냅샷 준비 중」 쪽을 이 표지로 안다 */
S.marker = async () => { const x = await fresh({ url: '/relay' });
    return { live: await x.page.evaluate(() => !!document.querySelector('meta[name="wd-refresh"]')), parsed: await x.page.evaluate((h) => !!new DOMParser().parseFromString(h, 'text/html').querySelector('meta[name="wd-refresh"]'), A.html), x }; };
"""


@pytest.fixture(scope="module")
def refresh_scene(tmp_path_factory):
    import console
    d = tmp_path_factory.mktemp("ssr")

    def page():                                                       # 진짜 트랙 화면 — 간격 20초만 2초로 줄인다
        html = console.render_relay([{"name": "demo", "running": True, "turn": 1, "cost_usd": 0.5}], "tok")
        assert 'content="20"' in html
        return html.replace('content="20"', 'content="2"')
    with pytest.MonkeyPatch.context() as mp:
        return run_scene((write_payload(d, mp, page, _REFRESH_SCENES), d / "p.json"))


@needs_browser
def test_self_refreshing_page_waits_for_the_window(refresh_scene):
    r = refresh_scene("refresh")
    assert r["idle"] == 2                                             # 창이 없으면 지금처럼 스스로 새로 고친다
    assert r["open"] == [0, True, "쓰는 중"] and r["sending"] == 0 and r["told"] == 0
    assert r["after"] == 1


@needs_browser
def test_self_refresh_does_not_abort_a_slow_answer(refresh_scene):
    """다시 받는 답이 간격(2초)보다 4초 늦어도 한 번 청하고 기다린다 — 끊고 또 청하면 「스냅샷 준비 중」 화면이 영영 안 열린다."""
    r = refresh_scene("slowreload")
    assert r["fresh2"] and r["navs"] == 2


@needs_browser
def test_self_refresh_does_not_cut_a_link_in_progress(refresh_scene):
    r = refresh_scene("link")
    assert "go=1" in r["url"] and r["navs"] == ["/relay", "/relay?go=1"]


@needs_browser
def test_self_refresh_resumes_after_a_navigation_that_stays_on_the_page(refresh_scene):
    r = refresh_scene("resume")
    assert r["dl"] == 2 and r["at40"] == 2                              # 이동이 있는 동안은 간격이 와도 안 끊는다
    assert r["at65"] == 3                                               # 넉넉한 기다림(60초) 뒤 한 번 다시 받는다


@needs_browser
def test_revived_page_keeps_one_refresh_timer(refresh_scene):
    r = refresh_scene("bfcache")
    assert r["armed"] == [60000] and r["twice"] == 1                    # 이동 중엔 넉넉한 기다림 하나, 되살아나면 간격 하나(둘이 아니다)


@needs_browser
def test_self_refreshing_page_works_without_scripts(refresh_scene):
    assert refresh_scene("noscript")["n"] == 2


@needs_browser
def test_refresh_marker_is_seen_by_the_overlay(refresh_scene):
    r = refresh_scene("marker")
    assert r["live"] and r["parsed"]
    assert 'meta[name="wd-refresh"]' in ui.NOTEOVER_JS and 'meta[http-equiv' not in ui.NOTEOVER_JS


def test_refresh_pages_have_no_bare_meta_and_others_have_neither():
    html = ui.page("t", "<p>b</p>", refresh=30)
    assert html.count('http-equiv="refresh"') == 1 and '<noscript><meta http-equiv="refresh" content="30"></noscript>' in html
    assert '<meta name="wd-refresh" content="30">' in html
    plain = ui.page("t", "<p>b</p>")
    assert "http-equiv" not in plain and 'name="wd-refresh"' not in plain and "<noscript>" not in plain[:plain.index("<body")]
