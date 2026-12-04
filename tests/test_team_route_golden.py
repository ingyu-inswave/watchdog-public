"""팀 모드 라우트 골든 — `/api/people…`·`/api/executors…`(이슈 #1157 P3 Task 10)·`/api/merge/submissions…`(#1161 P5 Task 7·8).

개인 모드 골든(`fixtures/route_golden.json`)은 팀 모드에서만 받는 라우트를 모른다(그 파일이 불변이어야 개인 모드가
그대로라는 증거다). 그래서 새 라우트의 상태·형식·표식은 **따로 둔 이 골든**(`fixtures/route_golden_team.json`)이 지킨다.
형식과 기록 칸은 개인 골든과 같다(`test_route_characterization._record` — 상태 코드, Content-Type 주 형식, 3xx 의
Location, 갈래 표식). 키는 `"<METHOD> <경로> [<주체>]"` 이고 주체는 personal(개인 모드·공유 토큰)·anon·member·admin·
executor(멤버 소유의 실행기 토큰)다. 모든 요청은 본문이 비어 있어 상태를 바꾸지 않는다(핸들러가 400·404 로 끝낸다).

다시 뜨는 것은 최후 수단이다(뜨는 순간 「원래 무엇이었나」가 사라진다):

    ROUTE_GOLDEN_TEAM_WRITE=tests/fixtures/route_golden_team.json \\
        python3 -m pytest tests/test_team_route_golden.py -q -p no:cacheprovider
"""
import json
import os
import pathlib
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
import config
import console
import people
import tracker
from helpers import LiveConsole
from test_route_characterization import FORM_CT, _record

GOLDEN = pathlib.Path(__file__).parent / "fixtures" / "route_golden_team.json"
SHARED = "team-route-golden-shared"
# 머지 bundle 끝점(팀 콘솔 P5 Task 7) — 실행기 토큰이 닿는 경로다(아래 `EXECUTOR_REACHABLE`).
# `…/open`(열린 제출 번호, 머지 실행기의 팀 ref 정리 — #1161 최종 리뷰 고침)도 같은 끝점 묶음이다.
MERGE_BUNDLE_GET = ["/api/merge/submissions", "/api/merge/submissions/1/bundle", "/api/merge/submissions/1/m",
                    "/api/merge/submissions/merged", "/api/merge/submissions/open"]
MERGE_BUNDLE_POST = ["/api/merge/submissions", "/api/merge/submissions/1/m", "/api/merge/submissions/merged",
                     "/api/merge/submissions/open"]
GET_PATHS = ["/api/people", "/api/people/", "/api/people/add", "/api/peoplex", "/api/executors",
             "/api/executors/", "/api/executors/new"] + MERGE_BUNDLE_GET
# 「지금 제출」(팀 콘솔 P5 Task 13) — 개인 모드는 옛 `/merge/` 갈래, 팀 모드는 개인 큐 주인 몫(`TEAM_PERSONAL_QUEUE`).
MERGE_SUBMIT_POST = ["/merge/submit"]
# `/merge` 두 칸의 상태 JSON 과 팀 큐 단추(팀 콘솔 P5 Task 15) — 개인 모드는 옛 갈래(404·폼 토큰 403), 팀 모드는
# `merge_queue.TEAM_POST_PERMS`(관리자 몫·주인 몫). 리플레이 세계에는 저장소·제출·일이 없어 상태를 바꾸지 않는다(404).
# `[executor]` 줄은 이 파일의 관례대로 경로 좁히기(`auth.path_allowed`) **전** 값이다 — `GET /api/merge/state [executor]`
# 의 200 은 「실행기 토큰이 읽는다」가 아니다. 지금 값은 `_expected` 가 401 로 잰다.
# 고침 1(룰링 T15b·T15c): 제출자의 확인 불가 게이트 다시 누르기, 관리자의 남의 개인 큐 정지(`/merge/halt`).
MERGE_STATE_GET = ["/api/merge/state"]
MERGE_TEAM_POST = ["/merge/submissions/1/cancel", "/merge/submissions/1/hold", "/merge/submissions/1/unhold",
                   "/merge/team/r1/halt", "/merge/team/r1/unhalt", "/merge/team/approve/1",
                   "/merge/team/uncertain-clear/1", "/merge/work/1/uncertain-clear",
                   "/merge/submissions/1/uncertain-clear", "/merge/halt"]
GET_PATHS += MERGE_STATE_GET
POST_PATHS = ["/api/people", "/api/people/", "/api/people/add", "/api/people/add/", "/api/people/role",
              "/api/people/disable", "/api/people/enable", "/api/people/nope", "/api/peoplex",
              "/api/executors", "/api/executors/", "/api/executors/new", "/api/executors/revoke",
              "/api/executors/default", "/api/executors/nope"] + MERGE_BUNDLE_POST + MERGE_SUBMIT_POST \
    + MERGE_TEAM_POST


# 의도한 변경 — 골든을 다시 뜨지 않고 여기 박는다(개인 골든의 `ALLOW` 와 같은 뜻). 실행기 토큰은 실행기 끝점
# (`/api/executor/…`)만 닿는다(결정 1158.4 의 6, 이슈 #1159 Task 5 — 진입의 `auth.path_allowed`). 그래서 `[executor]`
# 줄은 모두 골든과 달라야 하고, 지금 값이 이 기대값이어야 한다.
EXECUTOR_SCOPED = {"status": 401, "ctype": "application/json",
                   "marker": "keys:error | 이 토큰으로는 닿을 수 없는 경로다"}
# `/api/` 밖 경로(`/merge/submit`)의 같은 거절은 화면 꼴이다(`_scope_gate` 가 `post_resp_kind` 로 고른다).
EXECUTOR_SCOPED_HTML = {"status": 401, "ctype": "text/html", "marker": "관제소 | 이 토큰으로는 닿을 수 없는 경로다"}


def _scoped(key):
    return EXECUTOR_SCOPED if key.split()[1].startswith("/api/") else EXECUTOR_SCOPED_HTML


# 실행기 토큰이 닿는 줄(preflight F2) — 머지 bundle 끝점은 실행기 토큰 몫이라(`auth.path_allowed`) 골든 그대로여야 한다.
EXECUTOR_REACHABLE = frozenset([f"GET {p} [executor]" for p in MERGE_BUNDLE_GET]
                               + [f"POST {p} [executor]" for p in MERGE_BUNDLE_POST])


# 팀 모드 화면의 이름(이슈 #1263) — 드로어 머리와 탭 제목이 「팀 관제소」가 됐다. 화면 꼴(text/html) 표식의 앞머리만
# 바뀌고 상태·형식은 그대로다. 개인 모드 줄(`[personal]`)은 바뀌지 않아야 한다.
def _team_brand(key, rec):
    if key.endswith(" [personal]") or rec.get("ctype") != "text/html" \
            or not rec.get("marker", "").startswith(("관제소 | ", "관제소 · ")):
        return rec
    return {**rec, "marker": "팀 " + rec["marker"]}


def _expected(key, golden):
    if key in EXECUTOR_REACHABLE:
        return _team_brand(key, golden[key])
    return _team_brand(key, _scoped(key) if key.endswith(" [executor]") else golden[key])


def _cases():
    out = []
    for who in ("personal", "anon", "member", "admin", "executor"):
        out += [("GET", p, who) for p in GET_PATHS]
        out += [("POST", p, who) for p in POST_PATHS]
    return [(f"{m} {p} [{who}]", m, p, who) for m, p, who in out]


def _replay(monkeypatch):
    got = {}
    monkeypatch.setattr(console, "_read_token", lambda: SHARED)
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "", "secret_file": "/nonexistent"})
    for mode in ("personal", "team"):
        monkeypatch.setattr(config, "CONSOLE_MODE", mode)
        conn = tracker.connect()
        heads = {}
        try:
            if mode == "team":
                ada = people.add(conn, "ada", role="admin")
                mia = people.add(conn, "mia")
                for name, uid in (("admin", ada), ("member", mia)):
                    cookie, csrf = auth.login_start(conn, uid, ip="", ua="t")
                    heads[name] = {"Cookie": f"{auth.COOKIE}={cookie}", "X-Watchdog-Token": csrf}
                heads["executor"] = {"X-Watchdog-Token": people.executor_new(conn, mia, "tower")[1]}
                heads["anon"] = {}
            else:
                heads["personal"] = {"X-Watchdog-Token": SHARED}
        finally:
            conn.close()
        with LiveConsole() as lc:
            for key, method, path, who in _cases():
                if who not in heads:
                    continue
                h = dict(heads[who])
                body = b""
                if method == "POST":
                    h["Content-Type"] = FORM_CT
                    body = b"x=1"
                status, rh, text = lc.request(method, path, h, body)
                got[key] = _record(status, rh, text, [], [])
    return got


def test_team_routes_match_golden(monkeypatch):
    got = _replay(monkeypatch)
    target = os.environ.get("ROUTE_GOLDEN_TEAM_WRITE")
    if target:
        doc = {"_about": __doc__.split("\n\n")[0], "cases": got}
        pathlib.Path(target).write_text(json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
        pytest.skip(f"팀 골든을 새로 떴다: {target} ({len(got)}건)")
    golden = json.loads(GOLDEN.read_text())["cases"]
    assert sorted(got) == sorted(golden), (
        f"골든에만 {sorted(set(golden) - set(got))[:10]}, 지금만 {sorted(set(got) - set(golden))[:10]}")
    bad = [f"{k}\n    기대 {_expected(k, golden)}\n    지금 {got[k]}" for k in sorted(golden)
           if _expected(k, golden) != got[k]]
    same = [k for k in golden if k.endswith(" [executor]") and k not in EXECUTOR_REACHABLE
            and golden[k] == _scoped(k)]
    assert not same, f"골든과 같은데 의도한 변경으로 적힌 줄: {same}"
    assert not bad, f"골든과 다른 {len(bad)}건:\n" + "\n".join(bad[:40])


def test_golden_pins_the_decisions_that_matter():
    """골든이 값 없이 통과하지 않게 — 핵심 칸은 글자 그대로 박는다(권한 3층과 개인 모드 404)."""
    g = json.loads(GOLDEN.read_text())["cases"]
    assert g["GET /api/people [personal]"]["status"] == 404
    assert g["POST /api/people/add [personal]"]["status"] == 404
    assert g["GET /api/people [anon]"]["status"] == 401
    assert g["GET /api/people [member]"]["status"] == 200
    assert g["POST /api/people/add [member]"]["status"] == 403
    assert g["POST /api/people/add [admin]"]["status"] == 400
    assert g["POST /api/executors/new [member]"]["status"] == 400
    assert g["POST /api/executors/revoke [member]"]["status"] == 403
    assert g["POST /api/executors/revoke [admin]"]["status"] == 404
    assert g["POST /api/executors/new [executor]"]["status"] == 403
    assert g["POST /api/people/add [executor]"]["status"] == 403
    # `/merge` 두 칸(Task 15) — 상태 JSON 은 개인 모드에 없고(404) 팀 모드는 로그인한 사람 몫, 팀 큐 단추는 관리자 몫
    assert g["GET /api/merge/state [personal]"]["status"] == 404
    assert g["GET /api/merge/state [anon]"]["status"] == 401
    assert g["GET /api/merge/state [member]"]["status"] == 200
    for p in ("/merge/submissions/1/hold", "/merge/team/r1/halt", "/merge/team/approve/1",
              "/merge/team/uncertain-clear/1"):
        assert g[f"POST {p} [member]"]["status"] == 403, p
        assert g[f"POST {p} [admin]"]["status"] == 404, p          # 진입은 지나고 대상이 없다
    for p in ("/merge/submissions/1/cancel", "/merge/work/1/uncertain-clear", "/merge/submissions/1/uncertain-clear"):
        assert g[f"POST {p} [member]"]["status"] == 404, p         # 주인 몫 — 진입은 지나고 대상이 없다
    assert g["POST /merge/halt [admin]"]["status"] == 403          # 실행기 없는 관리자 — 대상 큐가 없다
    assert g["POST /merge/halt [personal]"]["status"] != 302       # 개인 모드엔 이 길이 없다(옛 갈래)
    # 머지 bundle 끝점 — 개인 모드는 옛 사슬의 404, 팀 모드는 실행기 토큰만(사람·아무도 아님은 401)
    for m, p in [("GET", p) for p in MERGE_BUNDLE_GET] + [("POST", p) for p in MERGE_BUNDLE_POST]:
        assert g[f"{m} {p} [personal]"]["status"] == 404, (m, p)
        for who in ("anon", "member", "admin"):
            assert g[f"{m} {p} [{who}]"]["status"] == 401, (m, p, who)
    assert g["POST /api/merge/submissions [executor]"]["status"] == 400        # 쿼리 없는 올리기
    assert g["GET /api/merge/submissions [executor]"]["status"] == 405
    assert g["GET /api/merge/submissions/1/bundle [executor]"]["status"] == 404  # 없는 제출
    assert g["POST /api/merge/submissions/1/m [executor]"]["status"] == 404
    assert g["GET /api/merge/submissions/merged [executor]"]["status"] == 400  # repo 없는 제출 후보(결정 T8a)
    assert g["POST /api/merge/submissions/merged [executor]"]["status"] == 405
    # 「지금 제출」 — 개인 모드는 옛 `/merge/` 갈래(폼 토큰 없음 → 403), 팀 모드는 로그인한 사람만(대상 실행기 검사 403)
    assert g["POST /merge/submit [personal]"]["status"] == 403
    assert g["POST /merge/submit [anon]"]["status"] == 401
    assert g["POST /merge/submit [member]"]["status"] == 403        # 기본 실행기가 없다 — 고를 큐가 없다
