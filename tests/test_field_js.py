"""web/field.js 의 판정(이슈 #20028 판 2) — 칸의 값에서 단추 글, 「열기」 제출인가, 안내 칸을 정한다. node 에 최소 가짜를 두고
`window.esqField.plan` 을 부른다(`tests/test_repos_js.py` 와 같은 방식). 화면에 옮기는 몫은 브라우저로 잰다."""
import json
import shutil
import subprocess

import pytest

import ui

DATA = {"repos": {"aa": {"at": "Alpha에서 시작", "to": "Alpha 로"}, "bb": {"at": "관제소에서 시작", "to": "관제소로"}},
        "issues": {"2026-11-24 한빛 은행": {"id": 7, "key": "aa", "live": False, "href": "/issues/7", "head": "#7 이 이미 있다",
                                        "say": {"bb": "글7"}},
                   "2026-11-24 산곳": {"id": 8, "key": "aa", "live": True, "href": "/issues/8", "head": "#8 세션이 살아 있다",
                                     "say": {"bb": "글8"}}}}


def plan(site, date, key):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — field.js 동작 검사를 건너뛴다")
    js = ("var document={querySelector:function(){return null}},window={};" + str(ui.FIELD_JS)
          + f"\nconsole.log(JSON.stringify(window.esqField.plan({json.dumps(DATA)},{json.dumps(site)},{json.dumps(date)},{json.dumps(key)})));")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_저장소를_안_고르면_잠긴다():
    got = plan("한빛 은행", "2026-11-24", "")
    assert (got["off"], got["say"], got["note"]) == (True, "저장소를 고르면 시작한다", None)


@pytest.mark.parametrize("site,date,key,say", [
    ("", "2026-11-24", "bb", "관제소에서 시작"), ("새곳", "2026-11-24", "bb", "관제소에서 시작"),
    ("한빛 은행", "2026-11-25", "bb", "관제소에서 시작"), ("한빛 은행", "", "bb", "관제소에서 시작"),
    ("한빛 은행", "2026-11-24", "aa", "Alpha에서 시작")])
def test_값이_안_갈리면_조용하다(site, date, key, say):
    assert plan(site, date, key) == {"icon": "support_agent", "say": say, "off": False, "open": False, "note": None}


def test_값이_다르면_무엇이_바뀌는지_말한다():
    got = plan("  한빛   은행 ", "2026-11-24", "bb")                              # 안쪽 공백은 서버처럼 하나로 본다
    assert got["note"] == {"head": "#7 이 이미 있다", "text": "글7", "href": "", "keep": "안 바꾸고 #7 열기"}
    assert (got["say"], got["open"]) == ("관제소에서 시작", False)


def test_산_세션이_있으면_띄운다고_말하지_않는다():
    got = plan("산곳", "2026-11-24", "bb")
    assert (got["icon"], got["say"], got["open"]) == ("edit", "관제소로 바꾸고 #8 열기", True)
    assert got["note"] == {"head": "#8 세션이 살아 있다", "text": "글8", "href": "/issues/8", "keep": "안 바꾸고 #8 열기"}
    got = plan("산곳", "2026-11-24", "aa")                                       # 바꿀 것이 없으면 열기만 한다
    assert (got["icon"], got["say"], got["open"], got["note"]) == ("support_agent", "#8 열기", True, None)
